"""
RAG Service — Orchestrates repository indexing.

WHY A SERVICE LAYER:
The indexer (indexer.py) knows how to chunk, embed, and store code.
But it doesn't know HOW to get the code — that's the VCS client's job.
This service bridges the gap: it fetches files from GitHub/GitLab,
filters out irrelevant files (binaries, node_modules, etc.),
and hands the code to the indexer.

SEPARATION OF CONCERNS:
- VCS client: knows how to talk to GitHub/GitLab APIs
- RAG indexer: knows how to chunk, embed, and store
- RAG service: knows WHICH files to index and coordinates the two

This means the indexer is testable without any API calls (just pass it
a dict of file paths → content), and the service is the only place
that touches both the VCS layer and the RAG layer.
"""

from sqlalchemy.ext.asyncio import AsyncSession
from src.rag.indexer import index_repository
from src.rag.chunker import detect_language

# Files we should never try to index
# WHY: Binary files, generated files, and dependency folders add noise
# and waste embedding API calls. A node_modules folder could have
# 10,000+ files — none of which are YOUR code.
SKIP_DIRECTORIES = {
    "node_modules", ".git", "__pycache__", ".venv", "venv",
    "dist", "build", ".next", ".nuxt", "coverage",
    ".tox", ".mypy_cache", ".pytest_cache", "eggs",
    ".eggs", "vendor", "bower_components",
}

SKIP_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
    ".woff", ".woff2", ".ttf", ".eot",
    ".pdf", ".zip", ".tar", ".gz", ".bz2",
    ".pyc", ".pyo", ".so", ".dll", ".dylib",
    ".lock", ".min.js", ".min.css",
    ".map",  # source maps
}

# Only index these extensions (keeps it focused)
# WHY: We support Python, JS, TS as code files,
# plus common config files (JSON, YAML, TOML, etc.)
INDEXABLE_EXTENSIONS = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs",
    ".json", ".yaml", ".yml", ".toml",
    ".md", ".txt", ".rst",
    ".env.example", ".gitignore",
    ".cfg", ".ini",
}


def should_index_file(file_path: str) -> bool:
    """
    Decide if a file should be indexed.

    We use a combination of skip-lists and allow-lists:
    1. Skip any file inside a known-bad directory (node_modules, .git, etc.)
    2. Skip known binary/generated extensions (.png, .lock, etc.)
    3. Only index files with extensions we recognize

    This keeps indexing fast and focused on actual source code.
    """
    parts = file_path.split("/")

    # Check if any directory in the path is in our skip list
    for part in parts[:-1]:  # All parts except the filename
        if part in SKIP_DIRECTORIES:
            return False

    # Check file extension
    filename = parts[-1]
    # Handle dotfiles like .gitignore
    if filename.startswith("."):
        return filename in {".gitignore", ".env.example"}

    # Check against skip extensions
    for ext in SKIP_EXTENSIONS:
        if filename.endswith(ext):
            return False

    # Check against allowed extensions
    for ext in INDEXABLE_EXTENSIONS:
        if filename.endswith(ext):
            return True

    return False


async def index_github_repo(
    db: AsyncSession,
    repo_id: int,
    owner: str,
    repo_name: str,
    branch: str = "main",
) -> dict:
    """
    Full indexing of a GitHub repository.

    Steps:
    1. Get the repo's file tree from GitHub (one API call)
    2. Filter to indexable files only
    3. Fetch content for each file
    4. Pass everything to the indexer

    Returns stats about what happened (chunked, embedded, skipped, etc.)
    """
    from src.vcs.github.service import get_github_client

    client = await get_github_client(owner, repo_name)

    try:
        # Step 1: Get the full file tree
        tree = await client.get_repo_tree(owner, repo_name, branch)
        print(f"[RAG] Found {len(tree)} files in {owner}/{repo_name}")

        # Step 2: Filter to indexable files
        indexable = [f for f in tree if should_index_file(f["path"])]
        print(f"[RAG] {len(indexable)} files are indexable (filtered from {len(tree)})")

        # Step 3: Fetch content for each file
        # WHY not parallel? GitHub rate limits are 5000 req/hr.
        # For most repos (<500 files), sequential is fine.
        # We can optimize with asyncio.gather later if needed.
        files: dict[str, str] = {}
        for item in indexable:
            try:
                content = await client.get_file_content_by_path(
                    owner, repo_name, item["path"], ref=branch
                )
                files[item["path"]] = content
            except Exception as e:
                print(f"[RAG] Failed to fetch {item['path']}: {e}")
                continue

        print(f"[RAG] Successfully fetched {len(files)} files")

        # Step 4: Index everything
        stats = await index_repository(db, repo_id, files)
        print(f"[RAG] Indexing complete: {stats}")

        return stats
    finally:
        await client.close()


async def index_changed_files(
    db: AsyncSession,
    repo_id: int,
    owner: str,
    repo_name: str,
    changed_files: list[str],
    branch: str = "main",
) -> dict:
    """
    Incremental indexing — only re-index files that changed.

    Called after a push to main. The webhook tells us which files changed,
    so we only fetch and re-index those specific files.

    WHY INCREMENTAL:
    If a push changes 3 files in a 500-file repo, there's no reason to
    re-embed all 500. We just re-index the 3 changed files.
    Combined with content hashing in the indexer, this makes ongoing
    indexing very fast and cheap.
    """
    from src.rag.indexer import index_files, delete_stale_chunks
    from src.rag.chunker import chunk_file
    from src.vcs.github.service import get_github_client

    client = await get_github_client(owner, repo_name)

    try:
        # Filter to indexable files
        indexable = [f for f in changed_files if should_index_file(f)]

        files: dict[str, str] = {}
        for file_path in indexable:
            try:
                content = await client.get_file_content_by_path(
                    owner, repo_name, file_path, ref=branch
                )
                files[file_path] = content
            except Exception as e:
                # File might have been deleted — that's OK
                print(f"[RAG] Could not fetch {file_path}: {e}")
                continue

        stats = await index_files(db, repo_id, files)

        # Clean up stale chunks for changed files
        for file_path, content in files.items():
            chunks = chunk_file(file_path, content)
            current_names = [c.chunk_name for c in chunks]
            deleted = await delete_stale_chunks(db, repo_id, file_path, current_names)
            stats["deleted"] += deleted

        return stats
    finally:
        await client.close()
