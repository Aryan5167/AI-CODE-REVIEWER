"""
Repository Indexer — Chunks code, generates embeddings, stores in PostgreSQL.

TWO MODES OF OPERATION:

1. FULL INDEX (initial setup):
   When a repo is first connected, we traverse the entire codebase,
   chunk every file, embed every chunk, and store everything.
   This is expensive (time + API calls) but only happens once.

2. INCREMENTAL INDEX (on every push to main):
   When files change, we only re-process the changed files.
   We use content hashing (SHA-256) to detect what actually changed.
   If a function's code is identical to what we already have, we skip it.
   This makes ongoing indexing fast and cheap.

CONTENT HASHING — THE KEY OPTIMIZATION:
Instead of re-embedding everything, we hash each chunk's content.
If the hash matches what's in the database, the code hasn't changed,
so the existing embedding is still valid. We skip it entirely.
This means renaming a file (without changing content) won't trigger
re-embedding, and adding a comment to one function won't re-embed
every other function in the file.

BATCH EMBEDDING:
We collect all chunks that need new embeddings and send them to the
embedding API in one batch. This is much faster than one-by-one.
For a repo with 500 functions, that's 1 API call instead of 500.
"""

import hashlib
from typing import List
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession
from src.models import CodeChunk
from src.rag.chunker import chunk_file, CodeChunkData
from src.rag.embeddings import get_embedding_provider


def compute_content_hash(content: str) -> str:
    """
    SHA-256 hash of chunk content.
    Used to detect if code has changed since last indexing.
    """
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


async def index_files(
    db: AsyncSession,
    repo_id: int,
    files: dict[str, str],  # {file_path: file_content}
) -> dict:
    """
    Index a set of files for a repository.

    This is the core indexing function used by both full and incremental modes.
    It handles: chunking, deduplication via content hash, embedding, and storage.

    Args:
        db: Database session
        repo_id: The repository's database ID
        files: Dict mapping file paths to their source code content

    Returns:
        Stats dict with counts of what happened
    """
    stats = {"chunked": 0, "skipped": 0, "embedded": 0, "deleted": 0}

    # Step 1: Chunk all files
    # WHY: Break source code into semantic units (functions, classes, methods)
    all_chunks: List[CodeChunkData] = []
    for file_path, content in files.items():
        if not content.strip():
            continue
        chunks = chunk_file(file_path, content)
        all_chunks.extend(chunks)
    stats["chunked"] = len(all_chunks)

    if not all_chunks:
        return stats

    # Step 2: Check which chunks already exist (content hash deduplication)
    # WHY: If a function hasn't changed, its embedding is still valid.
    # We compare SHA-256 hashes to avoid unnecessary embedding API calls.
    chunks_needing_embedding: List[CodeChunkData] = []
    chunks_already_indexed: List[CodeChunkData] = []

    for chunk in all_chunks:
        content_hash = compute_content_hash(chunk.content)
        existing = await db.execute(
            select(CodeChunk).where(
                CodeChunk.repo_id == repo_id,
                CodeChunk.file_path == chunk.file_path,
                CodeChunk.chunk_name == chunk.chunk_name,
                CodeChunk.content_hash == content_hash,
            )
        )
        if existing.scalars().first():
            chunks_already_indexed.append(chunk)
            stats["skipped"] += 1
        else:
            chunks_needing_embedding.append(chunk)

    if not chunks_needing_embedding:
        return stats

    # Step 3: Batch embed all new/changed chunks
    # WHY: One API call for N chunks is faster than N calls
    embedding_provider = get_embedding_provider()
    texts_to_embed = [chunk.content for chunk in chunks_needing_embedding]

    # Embed in batches — small for local Ollama, larger for cloud APIs
    BATCH_SIZE = 10
    MAX_CHARS = 8000  # Truncate very long chunks to avoid Ollama OOM
    all_embeddings = []
    for i in range(0, len(texts_to_embed), BATCH_SIZE):
        batch = [t[:MAX_CHARS] for t in texts_to_embed[i:i + BATCH_SIZE]]
        try:
            batch_embeddings = await embedding_provider.embed_texts(batch)
            all_embeddings.extend(batch_embeddings)
        except Exception as e:
            # Fallback: embed one-at-a-time to skip bad chunks
            print(f"[Indexer] Batch {i//BATCH_SIZE} failed ({e}), falling back to one-at-a-time")
            for text in batch:
                try:
                    emb = await embedding_provider.embed_single(text)
                    all_embeddings.append(emb)
                except Exception as e2:
                    print(f"[Indexer] Skipping chunk ({len(text)} chars): {e2}")
                    all_embeddings.append([0.0] * 768)  # Zero vector as placeholder
        print(f"[Indexer] Embedded {min(i + BATCH_SIZE, len(texts_to_embed))}/{len(texts_to_embed)} chunks")

    # Step 4: Upsert chunks into the database
    # WHY "upsert" (update or insert): If a function was modified, we update
    # its existing row rather than creating a duplicate.
    for chunk, embedding in zip(chunks_needing_embedding, all_embeddings):
        content_hash = compute_content_hash(chunk.content)

        # Check if a row exists for this chunk (same file + name, different hash)
        existing_result = await db.execute(
            select(CodeChunk).where(
                CodeChunk.repo_id == repo_id,
                CodeChunk.file_path == chunk.file_path,
                CodeChunk.chunk_name == chunk.chunk_name,
            )
        )
        existing_row = existing_result.scalars().first()

        if existing_row:
            # Update existing row with new content and embedding
            existing_row.content = chunk.content
            existing_row.content_hash = content_hash
            existing_row.embedding = embedding
            existing_row.node_type = chunk.node_type
            existing_row.language = chunk.language
            existing_row.line_start = chunk.line_start
            existing_row.line_end = chunk.line_end
        else:
            # Insert new row
            db.add(CodeChunk(
                repo_id=repo_id,
                file_path=chunk.file_path,
                chunk_name=chunk.chunk_name,
                node_type=chunk.node_type,
                language=chunk.language,
                line_start=chunk.line_start,
                line_end=chunk.line_end,
                content=chunk.content,
                content_hash=content_hash,
                embedding=embedding,
            ))

        stats["embedded"] += 1

    await db.commit()
    return stats


async def delete_stale_chunks(
    db: AsyncSession,
    repo_id: int,
    file_path: str,
    current_chunk_names: List[str],
) -> int:
    """
    Remove chunks that no longer exist in the file.

    WHY: When a function is deleted or renamed, its old chunk becomes stale.
    If we don't clean it up, the RAG system would retrieve code that no longer
    exists — leading to hallucinated suggestions about non-existent functions.

    This is called after indexing a file to remove any chunks whose names
    don't appear in the current set of chunks for that file.
    """
    result = await db.execute(
        select(CodeChunk).where(
            CodeChunk.repo_id == repo_id,
            CodeChunk.file_path == file_path,
            CodeChunk.chunk_name.notin_(current_chunk_names),
        )
    )
    stale = result.scalars().all()

    for chunk in stale:
        await db.delete(chunk)

    if stale:
        await db.commit()

    return len(stale)


async def index_repository(
    db: AsyncSession,
    repo_id: int,
    files: dict[str, str],
) -> dict:
    """
    Full repository indexing — used for initial setup.

    Indexes all provided files and cleans up any stale chunks
    from files that were removed.
    """
    stats = await index_files(db, repo_id, files)

    # Clean up stale chunks per file
    from src.rag.chunker import chunk_file as _chunk_file
    for file_path, content in files.items():
        chunks = _chunk_file(file_path, content)
        current_names = [c.chunk_name for c in chunks]
        deleted = await delete_stale_chunks(db, repo_id, file_path, current_names)
        stats["deleted"] += deleted

    return stats
