"""
End-to-end test for Phase 3: RAG Indexing Pipeline.

Tests the full flow: chunk → embed → store in PostgreSQL.
Uses mock embeddings so no external services needed (just PostgreSQL).

Run with: python test_indexing.py
"""

import asyncio
from sqlalchemy import select, func, text

# --- Test Setup ---
async def main():
    # Import after env is loaded
    from src.database import engine, Base, AsyncSessionLocal
    from src.models import Repository, CodeChunk
    from src.rag.chunker import chunk_file
    from src.rag.embeddings import get_embedding_provider
    from src.rag.indexer import index_files, index_repository, delete_stale_chunks
    from src.rag.service import should_index_file
    from src.config import settings

    print("=" * 60)
    print("Phase 3 — RAG Indexing Pipeline Test")
    print("=" * 60)
    print(f"Database: {settings.DATABASE_URL[:30]}...")
    print(f"Embedding provider: {settings.EMBEDDING_PROVIDER}")
    print()

    # Step 0: Create tables
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        # Step 1: Test the Chunker
        print("─" * 40)
        print("STEP 1: Testing Chunker")
        print("─" * 40)

        sample_python = '''
import os
from typing import List

def fetch_data(url: str, timeout: int = 30) -> dict:
    """Fetch data from an API endpoint."""
    response = requests.get(url, timeout=timeout)
    return response.json()

class DataProcessor:
    """Processes raw data into structured format."""

    def __init__(self, config: dict):
        self.config = config
        self.cache = {}

    def process(self, data: dict) -> List[dict]:
        """Transform raw data into processed records."""
        results = []
        for item in data["items"]:
            results.append(self._transform(item))
        return results

    def _transform(self, item: dict) -> dict:
        """Apply transformation rules to a single item."""
        return {
            "id": item["id"],
            "name": item["name"].strip(),
            "processed": True,
        }

def cleanup_temp_files(directory: str) -> int:
    """Remove temporary files from the given directory."""
    count = 0
    for f in os.listdir(directory):
        if f.endswith(".tmp"):
            os.remove(os.path.join(directory, f))
            count += 1
    return count
'''

        chunks = chunk_file("src/data_processor.py", sample_python)
        print(f"  Chunks extracted: {len(chunks)}")
        for c in chunks:
            print(f"    - {c.node_type:8s} | {c.chunk_name:20s} | lines {c.line_start}-{c.line_end}")
            if c.parent_name:
                print(f"      └─ parent: {c.parent_name}")

        assert len(chunks) >= 5, f"Expected at least 5 chunks (2 functions + 1 class + 2 methods), got {len(chunks)}"
        print("  ✓ Chunker working correctly\n")

        # Step 2: Test the Embedding Provider
        print("─" * 40)
        print("STEP 2: Testing Embedding Provider")
        print("─" * 40)

        provider = get_embedding_provider()
        print(f"  Provider: {provider.__class__.__name__}")

        test_texts = ["def hello(): pass", "class Foo: pass"]
        embeddings = await provider.embed_texts(test_texts)

        print(f"  Input texts: {len(test_texts)}")
        print(f"  Embeddings returned: {len(embeddings)}")
        print(f"  Dimensions per embedding: {len(embeddings[0])}")

        assert len(embeddings) == 2, "Should get 2 embeddings for 2 texts"
        assert len(embeddings[0]) == 1024, f"Expected 1024 dimensions, got {len(embeddings[0])}"

        # Test determinism (same input → same output)
        embeddings2 = await provider.embed_texts(test_texts)
        assert embeddings[0] == embeddings2[0], "Mock embeddings should be deterministic"
        print("  ✓ Embeddings working correctly\n")

        # Step 3: Test File Filtering
        print("─" * 40)
        print("STEP 3: Testing File Filter")
        print("─" * 40)

        test_paths = {
            "src/main.py": True,
            "src/utils.ts": True,
            "package.json": True,
            "README.md": True,
            "node_modules/lodash/index.js": False,
            ".git/HEAD": False,
            "__pycache__/main.cpython-311.pyc": False,
            "logo.png": False,
            ".env": False,
            "config.yaml": True,
        }

        all_correct = True
        for path, expected in test_paths.items():
            actual = should_index_file(path)
            status = "✓" if actual == expected else "✗"
            if actual != expected:
                all_correct = False
            print(f"  {status} {path}: {'INDEX' if actual else 'SKIP'} (expected {'INDEX' if expected else 'SKIP'})")

        assert all_correct, "Some file filter results were incorrect"
        print("  ✓ File filter working correctly\n")

        # Step 4: Test Full Indexing Pipeline (chunk → embed → store)
        print("─" * 40)
        print("STEP 4: Testing Full Indexing Pipeline")
        print("─" * 40)

        # Create a test repository record
        test_repo = Repository(
            platform="github",
            platform_repo_id=99999,
            name="test-repo",
            owner="test-owner",
            installation_id=None,
        )
        db.add(test_repo)
        await db.flush()  # Get the ID without committing
        repo_id = test_repo.id
        print(f"  Created test repo (id={repo_id})")

        # Index some files
        test_files = {
            "src/data_processor.py": sample_python,
            "src/config.json": '{"database": {"host": "localhost", "port": 5432}}',
        }

        stats = await index_repository(db, repo_id, test_files)
        print(f"  Indexing stats: {stats}")
        print(f"    - Chunked: {stats['chunked']} code units found")
        print(f"    - Embedded: {stats['embedded']} new embeddings created")
        print(f"    - Skipped: {stats['skipped']} unchanged (should be 0 on first run)")
        print(f"    - Deleted: {stats['deleted']} stale chunks removed")

        assert stats["chunked"] > 0, "Should have chunked something"
        assert stats["embedded"] > 0, "Should have embedded something"
        assert stats["skipped"] == 0, "Nothing to skip on first indexing"

        # Verify data in database
        result = await db.execute(
            select(func.count()).select_from(CodeChunk).where(CodeChunk.repo_id == repo_id)
        )
        chunk_count = result.scalar()
        print(f"\n  Database verification:")
        print(f"    - Chunks in DB: {chunk_count}")

        # Check that embeddings were actually stored
        result = await db.execute(
            select(CodeChunk).where(CodeChunk.repo_id == repo_id).limit(3)
        )
        sample_chunks = result.scalars().all()
        for sc in sample_chunks:
            has_embedding = sc.embedding is not None
            print(f"    - {sc.chunk_name:20s} | {sc.node_type:8s} | embedding: {'✓' if has_embedding else '✗'} | hash: {sc.content_hash[:12]}...")

        print("  ✓ Full indexing pipeline working\n")

        # Step 5: Test Incremental Indexing (re-index same files)
        print("─" * 40)
        print("STEP 5: Testing Incremental Indexing")
        print("─" * 40)

        stats2 = await index_repository(db, repo_id, test_files)
        print(f"  Re-indexing same files: {stats2}")
        print(f"    - Skipped: {stats2['skipped']} (should equal chunked — nothing changed)")
        print(f"    - Embedded: {stats2['embedded']} (should be 0 — all cached)")

        assert stats2["embedded"] == 0, "Re-indexing unchanged files should embed nothing"
        assert stats2["skipped"] == stats2["chunked"], "All chunks should be skipped"
        print("  ✓ Incremental indexing (deduplication) working\n")

        # Step 6: Test that modifying code triggers re-embedding
        print("─" * 40)
        print("STEP 6: Testing Modified Code Detection")
        print("─" * 40)

        modified_python = sample_python.replace(
            'def fetch_data(url: str, timeout: int = 30) -> dict:',
            'def fetch_data(url: str, timeout: int = 60, retries: int = 3) -> dict:'
        )

        stats3 = await index_repository(db, repo_id, {
            "src/data_processor.py": modified_python,
            "src/config.json": '{"database": {"host": "localhost", "port": 5432}}',
        })
        print(f"  Modified fetch_data signature: {stats3}")
        print(f"    - Embedded: {stats3['embedded']} (should be 1 — only fetch_data changed)")
        print(f"    - Skipped: {stats3['skipped']} (rest unchanged)")

        assert stats3["embedded"] >= 1, "Modified function should be re-embedded"
        print("  ✓ Change detection working\n")

        # Step 7: Test Stale Chunk Cleanup
        print("─" * 40)
        print("STEP 7: Testing Stale Chunk Cleanup")
        print("─" * 40)

        # Remove a function from the code
        reduced_python = '''
class DataProcessor:
    """Processes raw data into structured format."""

    def __init__(self, config: dict):
        self.config = config
        self.cache = {}

    def process(self, data: dict):
        """Transform raw data into processed records."""
        return [self._transform(item) for item in data["items"]]

    def _transform(self, item: dict) -> dict:
        return {"id": item["id"], "name": item["name"].strip()}
'''

        stats4 = await index_repository(db, repo_id, {
            "src/data_processor.py": reduced_python,
        })
        print(f"  Removed fetch_data and cleanup_temp_files: {stats4}")
        print(f"    - Deleted: {stats4['deleted']} stale chunks removed")

        assert stats4["deleted"] > 0, "Should have deleted stale chunks for removed functions"
        print("  ✓ Stale chunk cleanup working\n")

        # Cleanup: rollback so we don't leave test data
        await db.rollback()

        print("=" * 60)
        print("ALL TESTS PASSED ✓")
        print("=" * 60)
        print()
        print("Pipeline verified:")
        print("  Code → Chunker (Tree-sitter) → Embedder (mock)")
        print("    → PostgreSQL + pgvector")
        print("  Incremental indexing (content hash dedup) ✓")
        print("  Change detection ✓")
        print("  Stale chunk cleanup ✓")


if __name__ == "__main__":
    asyncio.run(main())
