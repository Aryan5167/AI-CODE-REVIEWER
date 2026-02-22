"""
End-to-end test for Phase 4: RAG Retrieval Pipeline.

Tests: index code → search for it → assemble context → verify RAGAnalyzer.
Uses mock embeddings (no external services needed except PostgreSQL).

Run with: python test_retrieval.py

WHAT THIS TESTS:
1. Dense search (vector similarity via pgvector)
2. Sparse search (keyword matching via ILIKE)
3. Hybrid search (RRF fusion of both)
4. Search term extraction from diffs
5. Token-budget context assembly
6. RAGAnalyzer integration with the pipeline
"""

import asyncio
from sqlalchemy import select, func, text


async def main():
    from src.database import engine, Base, AsyncSessionLocal
    from src.models import Repository, CodeChunk
    from src.rag.indexer import index_repository
    from src.rag.retriever import (
        dense_search, sparse_search, hybrid_search,
        extract_search_terms, reciprocal_rank_fusion,
    )
    from src.rag.context import assemble_context, estimate_tokens
    from src.review.analyzers.rag_analyzer import RAGAnalyzer
    from src.config import settings

    print("=" * 60)
    print("Phase 4 — RAG Retrieval Pipeline Test")
    print("=" * 60)
    print(f"Embedding provider: {settings.EMBEDDING_PROVIDER}")
    print()

    # Setup: create tables and index sample code
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        # --- Setup: Index a sample codebase ---
        print("─" * 40)
        print("SETUP: Indexing sample codebase")
        print("─" * 40)

        # Check if test repo already exists (idempotent for re-runs)
        from sqlalchemy import delete as sql_delete
        result = await db.execute(
            select(Repository).where(
                Repository.platform == "github",
                Repository.platform_repo_id == 88888,
            )
        )
        existing = result.scalars().first()

        if existing:
            test_repo = existing
            # Clean up old chunks from previous test runs
            await db.execute(
                sql_delete(CodeChunk).where(CodeChunk.repo_id == existing.id)
            )
            await db.commit()
        else:
            test_repo = Repository(
                platform="github",
                platform_repo_id=88888,
                name="test-retrieval-repo",
                owner="test-owner",
                installation_id=None,
            )
            db.add(test_repo)
            await db.flush()

        repo_id = test_repo.id

        # Sample codebase with multiple files
        sample_files = {
            "src/auth/service.py": '''
from typing import Optional
import jwt
from datetime import datetime, timedelta

class AuthService:
    """Handles user authentication and token management."""

    def __init__(self, secret_key: str, token_expiry: int = 3600):
        self.secret_key = secret_key
        self.token_expiry = token_expiry

    def create_token(self, user_id: int, roles: list[str]) -> str:
        """Generate a JWT token for a user."""
        payload = {
            "sub": user_id,
            "roles": roles,
            "exp": datetime.utcnow() + timedelta(seconds=self.token_expiry),
            "iat": datetime.utcnow(),
        }
        return jwt.encode(payload, self.secret_key, algorithm="HS256")

    def verify_token(self, token: str) -> Optional[dict]:
        """Verify and decode a JWT token."""
        try:
            return jwt.decode(token, self.secret_key, algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            return None
        except jwt.InvalidTokenError:
            return None
''',
            "src/auth/middleware.py": '''
from fastapi import Request, HTTPException
from src.auth.service import AuthService

async def auth_middleware(request: Request):
    """Extract and verify JWT from Authorization header."""
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")

    token = auth_header.split(" ")[1]
    auth_service = AuthService(secret_key="app-secret")
    payload = auth_service.verify_token(token)

    if not payload:
        raise HTTPException(status_code=401, detail="Invalid token")

    request.state.user_id = payload["sub"]
    request.state.roles = payload.get("roles", [])
''',
            "src/data/processor.py": '''
from typing import List, Dict

class DataProcessor:
    """Processes raw API data into structured format."""

    def __init__(self, config: dict):
        self.config = config
        self.cache = {}

    def process_batch(self, items: List[dict]) -> List[dict]:
        """Transform a batch of raw items."""
        return [self._transform(item) for item in items]

    def _transform(self, item: dict) -> dict:
        """Apply transformation rules to a single item."""
        return {
            "id": item["id"],
            "name": item.get("name", "").strip(),
            "processed": True,
            "timestamp": item.get("created_at"),
        }

    def invalidate_cache(self, key: str) -> None:
        """Remove a specific key from the cache."""
        self.cache.pop(key, None)
''',
            "src/api/routes.py": '''
from fastapi import APIRouter, Depends
from src.auth.middleware import auth_middleware
from src.data.processor import DataProcessor

router = APIRouter()

@router.get("/items")
async def get_items(request=Depends(auth_middleware)):
    """Fetch and process items for the authenticated user."""
    processor = DataProcessor(config={"max_items": 100})
    raw_data = await fetch_items_from_db(request.state.user_id)
    return processor.process_batch(raw_data)

@router.post("/items")
async def create_item(data: dict, request=Depends(auth_middleware)):
    """Create a new item."""
    return {"id": 1, "status": "created"}

async def fetch_items_from_db(user_id: int) -> list:
    """Placeholder for database fetch."""
    return []
''',
        }

        stats = await index_repository(db, repo_id, sample_files)
        print(f"  Indexed: {stats}")
        print()

        # Verify chunks are in the database
        result = await db.execute(
            select(func.count()).select_from(CodeChunk).where(CodeChunk.repo_id == repo_id)
        )
        total_chunks = result.scalar()
        print(f"  Total chunks in DB: {total_chunks}")
        print()

        # ─── TEST 1: Search Term Extraction ───
        print("─" * 40)
        print("TEST 1: Search Term Extraction from Diffs")
        print("─" * 40)

        sample_diff = """
@@ -5,10 +5,15 @@
 from src.auth.middleware import auth_middleware
+from src.data.processor import DataProcessor

 @router.get("/items")
-async def get_items():
+async def get_items(request=Depends(auth_middleware)):
     processor = DataProcessor(config={"max_items": 100})
-    return processor.process_batch([])
+    raw_data = await fetch_items_from_db(request.state.user_id)
+    return processor.process_batch(raw_data)
+
+def validate_input(data: dict) -> bool:
+    return "name" in data and len(data["name"]) > 0
"""

        terms = extract_search_terms(sample_diff)
        print(f"  Diff mentions: auth_middleware, DataProcessor, process_batch, etc.")
        print(f"  Extracted terms: {terms}")

        # Should find key identifiers
        assert any("DataProcessor" in t for t in terms), "Should extract DataProcessor"
        assert any("auth_middleware" in t for t in terms), "Should extract auth_middleware"
        assert any("process_batch" in t for t in terms), "Should extract process_batch"
        print("  ✓ Key identifiers extracted correctly\n")

        # ─── TEST 2: Sparse Search ───
        print("─" * 40)
        print("TEST 2: Sparse Search (keyword matching)")
        print("─" * 40)

        sparse_results = await sparse_search(
            db, repo_id,
            search_terms=["DataProcessor", "process_batch"],
            limit=10,
        )
        print(f"  Searched for: ['DataProcessor', 'process_batch']")
        print(f"  Found {len(sparse_results)} chunks:")
        for chunk in sparse_results:
            print(f"    - {chunk.file_path}::{chunk.chunk_name} ({chunk.node_type})")

        assert len(sparse_results) > 0, "Should find DataProcessor or process_batch"
        found_names = [c.chunk_name for c in sparse_results]
        assert "DataProcessor" in found_names or "process_batch" in found_names, \
            "Should find DataProcessor or process_batch by name"
        print("  ✓ Sparse search finds correct chunks\n")

        # ─── TEST 3: Dense Search ───
        print("─" * 40)
        print("TEST 3: Dense Search (vector similarity)")
        print("─" * 40)

        from src.rag.embeddings import get_embedding_provider
        provider = get_embedding_provider()

        # Embed a query related to authentication
        query = "verify JWT token and check user permissions"
        query_embedding = await provider.embed_single(query)

        dense_results = await dense_search(
            db, repo_id, query_embedding, limit=5
        )
        print(f"  Query: '{query}'")
        print(f"  Found {len(dense_results)} chunks:")
        for chunk, distance in dense_results:
            print(f"    - {chunk.file_path}::{chunk.chunk_name} (distance={distance:.4f})")

        assert len(dense_results) > 0, "Should find some chunks via vector search"
        print("  ✓ Dense search returns results (note: with mock embeddings,")
        print("    relevance ranking isn't meaningful — real embeddings needed)\n")

        # ─── TEST 4: Hybrid Search (RRF) ───
        print("─" * 40)
        print("TEST 4: Hybrid Search (dense + sparse + RRF)")
        print("─" * 40)

        hybrid_results = await hybrid_search(
            db=db,
            repo_id=repo_id,
            query_text=sample_diff,
            search_terms=["DataProcessor", "auth_middleware", "process_batch"],
            top_k=5,
        )
        print(f"  Combined search for diff-related context:")
        print(f"  Found {len(hybrid_results)} chunks (top 5):")
        for i, chunk in enumerate(hybrid_results, 1):
            print(f"    [{i}] {chunk.file_path}::{chunk.chunk_name} "
                  f"(score={chunk.score:.4f}, {chunk.node_type})")

        assert len(hybrid_results) > 0, "Hybrid search should return results"
        print("  ✓ Hybrid search merges dense + sparse results\n")

        # ─── TEST 5: Context Assembly ───
        print("─" * 40)
        print("TEST 5: Token-Budget Context Assembly")
        print("─" * 40)

        context = assemble_context(hybrid_results, token_budget=4000)
        context_tokens = estimate_tokens(context)
        print(f"  Assembled context:")
        print(f"    - Token estimate: {context_tokens} (budget: 4000)")
        print(f"    - Character count: {len(context)}")
        print(f"    - Contains numbered citations: {'[1]' in context}")
        print(f"    - Contains file paths: {'src/' in context}")
        print()
        # Show first few lines
        preview_lines = context.split("\n")[:10]
        for line in preview_lines:
            print(f"    | {line}")
        print(f"    | ... ({len(context.split(chr(10)))} total lines)")

        assert context_tokens <= 4500, "Context should roughly respect token budget"
        assert "[1]" in context, "Context should have numbered citations"
        assert "Repository Context" in context, "Context should have header"
        print("\n  ✓ Context assembled with citations and within budget\n")

        # ─── TEST 6: RAGAnalyzer Integration ───
        print("─" * 40)
        print("TEST 6: RAGAnalyzer Pipeline Integration")
        print("─" * 40)

        rag_analyzer = RAGAnalyzer()
        metadata = {
            "repo_id": repo_id,
            "diff": sample_diff,
            "filename": "src/api/routes.py",
            "db_session": db,  # Pass the existing session to avoid nested session issues
        }

        # Run the RAG analyzer
        comments = await rag_analyzer.analyze("", metadata)

        print(f"  Comments returned: {len(comments)} (expected 0 — RAG doesn't produce comments)")
        print(f"  rag_context injected: {'rag_context' in metadata}")
        print(f"  rag_context length: {len(metadata.get('rag_context', ''))} chars")

        if metadata.get("rag_context"):
            print(f"  rag_context preview (first 200 chars):")
            print(f"    {metadata['rag_context'][:200]}...")

        assert len(comments) == 0, "RAG analyzer should not produce comments"
        assert "rag_context" in metadata, "RAG analyzer should inject rag_context into metadata"
        assert len(metadata["rag_context"]) > 0, "rag_context should not be empty"
        print("\n  ✓ RAGAnalyzer correctly enriches metadata\n")

        # Cleanup
        await db.rollback()

        print("=" * 60)
        print("ALL PHASE 4 TESTS PASSED ✓")
        print("=" * 60)
        print()
        print("Pipeline verified:")
        print("  Diff → Extract Terms → Hybrid Search (dense + sparse)")
        print("    → RRF Fusion → Context Assembly → RAGAnalyzer")
        print()
        print("The full review flow is now:")
        print("  1. ASTAnalyzer   → static analysis (blocking)")
        print("  2. RAGAnalyzer   → retrieves codebase context (enrichment)")
        print("  3. LLMAnalyzer   → semantic review WITH context (non-blocking)")


if __name__ == "__main__":
    asyncio.run(main())
