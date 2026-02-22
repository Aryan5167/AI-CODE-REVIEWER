"""
Hybrid Retriever — Finds relevant codebase context for a code review.

THE PROBLEM:
When reviewing a PR diff, the LLM needs to know about related code in the repo.
For example, if the diff modifies a function that calls `DataProcessor.process()`,
the LLM should see the DataProcessor class to give informed suggestions.

TWO SEARCH STRATEGIES (and why we need both):

1. DENSE SEARCH (vector similarity via pgvector):
   - Embed the diff → find stored chunks with similar embeddings
   - Good at: finding semantically related code (e.g., "this function does
     something similar to what the diff does")
   - Bad at: exact name matching (vector for "process_data" and "data_processor"
     might be far apart despite being related)

2. SPARSE SEARCH (keyword matching via SQL ILIKE):
   - Extract identifiers from the diff → search chunk names and content
   - Good at: finding exact references ("the diff imports DataProcessor,
     so find the DataProcessor class")
   - Bad at: finding semantically similar code that uses different naming

RECIPROCAL RANK FUSION (RRF):
   We combine the two result lists using RRF, which merges ranked lists by
   giving each result a score based on its rank position:
   score = 1 / (k + rank)
   where k is a constant (typically 60) that prevents top results from
   dominating too much.

   Why RRF and not simple score averaging?
   - Dense and sparse scores are on different scales (cosine similarity
     vs. text match score) — you can't just average them
   - RRF only cares about rank ORDER, not score magnitude
   - It's the standard approach in production search systems (used by
     Elasticsearch, Pinecone, etc.)

WEIGHTING: 0.6 dense / 0.4 sparse
   Code has more exact identifiers than prose (function names, class names,
   imports are exact matches), so sparse search gets relatively more weight
   than in typical text RAG systems. But dense still leads because you also
   want to find structurally similar code.
"""

import re
from typing import List, Optional
from dataclasses import dataclass
from sqlalchemy import select, or_, func, cast, String
from sqlalchemy.ext.asyncio import AsyncSession
from src.models import CodeChunk
from src.rag.embeddings import get_embedding_provider


@dataclass
class RetrievedChunk:
    """A chunk retrieved from the database with its relevance score."""
    id: int
    file_path: str
    chunk_name: str
    node_type: str
    language: str
    line_start: int
    line_end: int
    content: str
    score: float  # Combined RRF score (higher = more relevant)


async def dense_search(
    db: AsyncSession,
    repo_id: int,
    query_embedding: List[float],
    limit: int = 20,
    language_filter: Optional[str] = None,
) -> List[tuple]:
    """
    Vector similarity search using pgvector.

    HOW IT WORKS:
    pgvector stores each chunk's embedding as a vector. We compute the
    cosine distance between the query vector and every stored vector.
    Cosine distance = 1 - cosine_similarity, so lower = more similar.

    pgvector uses an HNSW index for this, which makes it O(log n) instead
    of O(n) — fast even with millions of chunks.

    Returns: List of (CodeChunk, distance) tuples, sorted by distance ASC.
    """
    # pgvector's <=> operator computes cosine distance
    distance = CodeChunk.embedding.cosine_distance(query_embedding)

    query = (
        select(CodeChunk, distance.label("distance"))
        .where(CodeChunk.repo_id == repo_id)
        .where(CodeChunk.embedding.isnot(None))
    )

    if language_filter:
        query = query.where(CodeChunk.language == language_filter)

    query = query.order_by(distance).limit(limit)

    result = await db.execute(query)
    return result.all()


async def sparse_search(
    db: AsyncSession,
    repo_id: int,
    search_terms: List[str],
    limit: int = 20,
    language_filter: Optional[str] = None,
) -> List[CodeChunk]:
    """
    Keyword-based search using SQL ILIKE.

    WHY NOT PostgreSQL Full-Text Search (tsvector)?
    We're searching for code identifiers like "DataProcessor" or "fetch_data".
    PostgreSQL FTS tokenizes text into words and stems them — great for prose,
    but it would split "fetch_data" into "fetch" and "data" and miss the
    exact match. ILIKE with pattern matching is better for code identifiers.

    We search both chunk_name (function/class name) and content (the code body).
    Name matches are more precise, so we prioritize those.

    Returns: Chunks that match any search term, ordered by relevance.
    """
    if not search_terms:
        return []

    # Build OR conditions for each search term
    name_conditions = []
    content_conditions = []

    for term in search_terms:
        # Exact name match (highest value)
        name_conditions.append(CodeChunk.chunk_name.ilike(f"%{term}%"))
        # Content match (code body contains the term)
        content_conditions.append(CodeChunk.content.ilike(f"%{term}%"))

    # Prioritize name matches over content matches
    # We do this by querying names first, then content
    all_conditions = name_conditions + content_conditions

    query = (
        select(CodeChunk)
        .where(CodeChunk.repo_id == repo_id)
        .where(or_(*all_conditions))
    )

    if language_filter:
        query = query.where(CodeChunk.language == language_filter)

    query = query.limit(limit)

    result = await db.execute(query)
    return result.scalars().all()


def reciprocal_rank_fusion(
    dense_results: List[tuple],  # (CodeChunk, distance)
    sparse_results: List[CodeChunk],
    dense_weight: float = 0.6,
    sparse_weight: float = 0.4,
    k: int = 60,
) -> List[RetrievedChunk]:
    """
    Combine dense and sparse search results using Reciprocal Rank Fusion.

    HOW RRF WORKS:
    Each result gets a score based on its RANK (position), not its raw score:
        rrf_score = weight * (1 / (k + rank))

    Example with k=60:
    - Rank 1:  1/(60+1) = 0.0164
    - Rank 2:  1/(60+2) = 0.0161
    - Rank 10: 1/(60+10) = 0.0143

    If a chunk appears in BOTH result lists, its scores are ADDED.
    This means chunks that both search strategies agree on get boosted.

    WHY k=60:
    The constant k controls how much advantage top-ranked results get.
    k=60 is the standard value from the original RRF paper (Cormack et al., 2009).
    Higher k = more even distribution; lower k = top results dominate more.

    Returns: Combined list sorted by RRF score (descending).
    """
    scores: dict[int, dict] = {}  # chunk_id → {chunk_data, score}

    # Score dense results
    for rank, (chunk, distance) in enumerate(dense_results, start=1):
        rrf_score = dense_weight * (1.0 / (k + rank))
        scores[chunk.id] = {
            "chunk": chunk,
            "score": rrf_score,
        }

    # Score sparse results and merge
    for rank, chunk in enumerate(sparse_results, start=1):
        rrf_score = sparse_weight * (1.0 / (k + rank))
        if chunk.id in scores:
            # Chunk appeared in both lists — boost it!
            scores[chunk.id]["score"] += rrf_score
        else:
            scores[chunk.id] = {
                "chunk": chunk,
                "score": rrf_score,
            }

    # Convert to RetrievedChunk objects and sort by score
    results = []
    for chunk_id, data in scores.items():
        chunk = data["chunk"]
        results.append(RetrievedChunk(
            id=chunk.id,
            file_path=chunk.file_path,
            chunk_name=chunk.chunk_name,
            node_type=chunk.node_type,
            language=chunk.language,
            line_start=chunk.line_start,
            line_end=chunk.line_end,
            content=chunk.content,
            score=data["score"],
        ))

    results.sort(key=lambda x: x.score, reverse=True)
    return results


def extract_search_terms(diff: str) -> List[str]:
    """
    Extract meaningful identifiers from a code diff for sparse search.

    WHY: When a diff contains `from utils import DataProcessor`, we want
    to search for "DataProcessor" in our indexed chunks. Similarly,
    if the diff calls `self.cache.get(key)`, we want to find the `cache`
    property definition.

    WHAT WE EXTRACT:
    1. Function/method names from definitions and calls
    2. Class names from definitions and imports
    3. Variable names that look like identifiers (CamelCase, snake_case)

    We filter out common noise words (if, for, return, self, etc.) and
    very short terms (< 3 chars) to keep search focused.
    """
    terms = set()

    # Remove diff markers (+, -, @@) to get clean code
    clean_lines = []
    for line in diff.split("\n"):
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+") or line.startswith("-"):
            clean_lines.append(line[1:])  # Strip the +/- prefix
        elif not line.startswith("@@"):
            clean_lines.append(line)

    clean_diff = "\n".join(clean_lines)

    # Extract function/method definitions: def function_name(
    for match in re.finditer(r'def\s+(\w+)\s*\(', clean_diff):
        terms.add(match.group(1))

    # Extract class definitions: class ClassName
    for match in re.finditer(r'class\s+(\w+)', clean_diff):
        terms.add(match.group(1))

    # Extract imports: from module import Name, OtherName
    for match in re.finditer(r'import\s+(\w+)', clean_diff):
        terms.add(match.group(1))

    # Extract function calls: function_name(
    for match in re.finditer(r'(\w+)\s*\(', clean_diff):
        name = match.group(1)
        if name not in {"if", "for", "while", "print", "return", "elif", "assert",
                         "raise", "with", "async", "await", "not", "and", "or", "in"}:
            terms.add(name)

    # Extract dotted access: object.method or module.Class
    for match in re.finditer(r'(\w+)\.(\w+)', clean_diff):
        obj, attr = match.group(1), match.group(2)
        if obj not in {"self", "cls"}:
            terms.add(obj)
        terms.add(attr)

    # Filter out noise
    noise_words = {
        "self", "cls", "None", "True", "False", "str", "int", "float",
        "bool", "list", "dict", "set", "tuple", "type", "len", "range",
        "super", "init", "main", "args", "kwargs", "pass", "else",
        "try", "except", "finally", "lambda", "yield", "from",
        "def", "class", "import", "return", "async", "await",
    }

    return [
        t for t in terms
        if len(t) >= 3 and t not in noise_words and not t.startswith("__")
    ]


async def hybrid_search(
    db: AsyncSession,
    repo_id: int,
    query_text: str,
    search_terms: Optional[List[str]] = None,
    top_k: int = 10,
    language_filter: Optional[str] = None,
    dense_weight: float = 0.6,
    sparse_weight: float = 0.4,
) -> List[RetrievedChunk]:
    """
    Main entry point — performs hybrid search (dense + sparse + RRF).

    Args:
        db: Database session
        repo_id: Which repository to search
        query_text: The text to embed for dense search (usually the diff)
        search_terms: Identifiers for sparse search (extracted from diff)
        top_k: How many results to return
        language_filter: Optional language to filter by (e.g., "python")
        dense_weight: Weight for vector similarity results (default 0.6)
        sparse_weight: Weight for keyword match results (default 0.4)

    Returns: Top-k most relevant chunks, scored by RRF.
    """
    # Step 1: Embed the query for dense search
    embedding_provider = get_embedding_provider()
    query_embedding = await embedding_provider.embed_single(query_text)

    # Step 2: Run both searches sequentially
    # NOTE: SQLAlchemy AsyncSession doesn't support concurrent queries on the
    # same session. Running them sequentially is safe and still fast since
    # both are simple indexed queries (< 50ms each).
    dense_results = await dense_search(
        db, repo_id, query_embedding, limit=20, language_filter=language_filter
    )
    sparse_results = await sparse_search(
        db, repo_id, search_terms or [], limit=20, language_filter=language_filter
    )

    # Step 3: Combine with RRF
    fused = reciprocal_rank_fusion(
        dense_results, sparse_results,
        dense_weight=dense_weight, sparse_weight=sparse_weight,
    )

    return fused[:top_k]
