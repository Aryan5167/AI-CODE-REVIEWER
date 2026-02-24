"""
RAG Analyzer — Enriches LLM reviews with codebase context.

HOW IT FITS IN THE PIPELINE:
The review pipeline runs analyzers in two stages:
1. Blocking (ASTAnalyzer) → stops on critical syntax errors
2. Non-blocking (RAGAnalyzer, LLMAnalyzer) → runs concurrently

BUT there's a subtlety: the RAGAnalyzer doesn't produce review comments.
Instead, it retrieves relevant code from the repo and adds it to the
metadata dict. The LLMAnalyzer then reads that context from metadata
and includes it in the LLM prompt.

WHY NOT A SEPARATE LLM CALL?
We could have RAG do its own LLM call, but that would mean:
- 2 LLM calls per file (expensive, slow)
- The LLM reasoning is split across two calls (less coherent)
- Harder to maintain prompt consistency

Instead, RAG enriches the SINGLE LLM call with context. One call,
better context, lower cost.

ORDERING:
Since RAGAnalyzer must run BEFORE LLMAnalyzer (it provides context
the LLM needs), we need to ensure it runs first in the non-blocking
stage. The pipeline runs non-blocking analyzers concurrently with
asyncio.gather, so we need a different approach.

SOLUTION: We run RAG as a "pre-enrichment" step rather than a
parallel analyzer. The pipeline checks for RAG analyzers and runs
them first, then runs the rest with the enriched metadata.
"""

from typing import List, Dict, Any
from src.review.schemas import ReviewComment
from src.rag.retriever import hybrid_search, extract_search_terms
from src.rag.context import assemble_context
from src.database import AsyncSessionLocal


class RAGAnalyzer:
    """
    Retrieves relevant codebase context and enriches the review metadata.

    This analyzer doesn't produce ReviewComments directly. Instead, it:
    1. Extracts search terms from the diff
    2. Runs hybrid search against the indexed codebase
    3. Assembles context into a formatted text block
    4. Stores the context in metadata["rag_context"] for the LLM to use

    The LLM prompt template includes a {rag_context} slot that gets
    filled with this retrieved context.
    """
    name = "rag_context"
    is_blocking = False
    is_enrichment = True  # Flag so the pipeline knows to run this first

    async def analyze(self, content: str, metadata: Dict[str, Any]) -> List[ReviewComment]:
        """
        Retrieve codebase context and store it in metadata.

        Returns empty comments list (RAG doesn't produce comments directly).
        The value it adds is the metadata["rag_context"] side-effect.
        """
        repo_id = metadata.get("repo_id")
        diff = metadata.get("diff", "")

        # If no repo_id, we can't search (repo hasn't been indexed)
        if not repo_id:
            print("[RAGAnalyzer] No repo_id in metadata — skipping RAG context")
            metadata["rag_context"] = ""
            return []

        # If no diff, nothing to search for
        if not diff:
            print("[RAGAnalyzer] No diff provided — skipping RAG context")
            metadata["rag_context"] = ""
            return []

        try:
            print(f"[RAGAnalyzer] Searching for relevant codebase context...")

            # Step 1: Extract search terms from the diff
            search_terms = extract_search_terms(diff)
            print(f"[RAGAnalyzer] Extracted {len(search_terms)} search terms: {search_terms[:10]}")

            # Step 2: Detect language from filename for filtering
            filename = metadata.get("filename", "")
            language = self._detect_language(filename)

            # Step 3: Run hybrid search
            # Use provided db session from metadata (for testing/shared sessions)
            # or create a new one (production path)
            db_session = metadata.get("db_session")
            if db_session:
                chunks = await hybrid_search(
                    db=db_session,
                    repo_id=repo_id,
                    query_text=diff,
                    search_terms=search_terms,
                    top_k=10,
                    language_filter=language,
                )
            else:
                async with AsyncSessionLocal() as db:
                    chunks = await hybrid_search(
                        db=db,
                        repo_id=repo_id,
                        query_text=diff,
                        search_terms=search_terms,
                        top_k=10,
                        language_filter=language,
                    )

            print(f"[RAGAnalyzer] Retrieved {len(chunks)} relevant chunks")

            if chunks:
                for i, c in enumerate(chunks[:5], 1):
                    print(f"  [{i}] {c.file_path}::{c.chunk_name} (score={c.score:.4f})")

            # Step 4: Assemble context with token budget
            rag_context = assemble_context(chunks, token_budget=4000)

            # Step 5: Store in metadata for LLMAnalyzer to use
            metadata["rag_context"] = rag_context

            return []  # RAG doesn't produce comments

        except Exception as e:
            # Compact error logging — avoid full stack traces for known issues
            # (e.g., Ollama not running, connection refused)
            err_str = str(e)
            if "ConnectError" in type(e).__name__ or "Connection refused" in err_str:
                print(f"[RAGAnalyzer] Embedding service unavailable — skipping RAG context")
            else:
                print(f"[RAGAnalyzer] Error during retrieval: {e}")
                import traceback
                traceback.print_exc()
            metadata["rag_context"] = ""
            return []  # Graceful failure — LLM still works without context

    @staticmethod
    def _detect_language(filename: str) -> str | None:
        """Map filename extension to language for search filtering."""
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        lang_map = {
            "py": "python",
            "js": "javascript",
            "jsx": "javascript",
            "ts": "typescript",
            "tsx": "typescript",
            "mjs": "javascript",
            "cjs": "javascript",
        }
        return lang_map.get(ext)
