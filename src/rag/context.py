"""
Context Assembler — Formats retrieved chunks into LLM-ready context.

THE PROBLEM:
We've retrieved the top-K most relevant code chunks from the repo.
Now we need to format them into a context block that the LLM can use.
But we can't just dump everything in — LLMs have context window limits,
and more importantly, too much context dilutes the signal.

TOKEN BUDGET:
We allocate ~4000 tokens for RAG context within an ~8000 token total prompt.
The rest is: system prompt (~1500), diff (~2000), instructions (~500).

Why not use more? Research shows that stuffing too much context actually
HURTS LLM performance — the model gets confused about which parts are
relevant. A focused 4000-token context with 5 highly relevant chunks
outperforms a 16000-token context with 30 chunks of varying relevance.

NUMBERED CITATIONS:
Each chunk gets a number [1], [2], etc. We instruct the LLM to cite
these numbers when making suggestions. This has two benefits:
1. HALLUCINATION REDUCTION: If the LLM can't cite a source, it's likely
   making something up — the citation requirement acts as a "grounding check"
2. TRACEABILITY: Developers can verify the suggestion by checking the
   cited source code

TOKEN ESTIMATION:
We use a simple 4 chars ≈ 1 token heuristic. This isn't exact (real
tokenizers are subword-based), but it's close enough for budgeting.
Over-estimating tokens is better than under-estimating (we'd rather
include slightly less context than blow the token limit).
"""

from typing import List
from src.rag.retriever import RetrievedChunk


def estimate_tokens(text: str) -> int:
    """
    Rough token estimation: ~4 characters per token.

    WHY 4 CHARS:
    English text averages ~4 chars/token. Code is slightly higher (~3.5)
    because of short tokens like (), {}, =, etc. We use 4 to be conservative
    (better to slightly undercount context than overflow the window).

    For precision, you'd use tiktoken or the model's actual tokenizer,
    but that adds a dependency and the difference is ~10%.
    """
    return len(text) // 4


def assemble_context(
    chunks: List[RetrievedChunk],
    token_budget: int = 4000,
) -> str:
    """
    Format retrieved chunks into a numbered context block for the LLM.

    Output format:
    ```
    ## Repository Context

    [1] src/data_processor.py :: DataProcessor (class, lines 9-29)
    ```python
    class DataProcessor:
        def __init__(self, config):
            ...
    ```

    [2] src/utils.py :: fetch_data (function, lines 4-7)
    ```python
    def fetch_data(url, timeout=30):
        ...
    ```
    ```

    The numbered format lets us instruct the LLM to cite sources:
    "Based on [1], the DataProcessor class expects a config dict..."

    TRUNCATION STRATEGY:
    We add chunks one by one in relevance order (highest score first).
    When adding the next chunk would exceed the token budget, we stop.
    This ensures the most relevant chunks always make it in.
    """
    if not chunks:
        return ""

    header = "## Repository Context\n\n"
    header += (
        "The following code from the repository is relevant to this review. "
        "Reference these by number (e.g., [1]) when making suggestions.\n\n"
    )

    tokens_used = estimate_tokens(header)
    context_parts = [header]
    chunks_included = 0

    for i, chunk in enumerate(chunks, start=1):
        # Format this chunk
        chunk_text = (
            f"[{i}] {chunk.file_path} :: {chunk.chunk_name} "
            f"({chunk.node_type}, lines {chunk.line_start}-{chunk.line_end})\n"
            f"```{chunk.language}\n"
            f"{chunk.content.rstrip()}\n"
            f"```\n\n"
        )

        chunk_tokens = estimate_tokens(chunk_text)

        # Check if adding this chunk would exceed the budget
        if tokens_used + chunk_tokens > token_budget:
            # Don't add this chunk — we're over budget
            # But always include at least 1 chunk (even if it's big)
            if chunks_included == 0:
                context_parts.append(chunk_text)
                chunks_included += 1
            break

        context_parts.append(chunk_text)
        tokens_used += chunk_tokens
        chunks_included += 1

    # Add a footer showing how many chunks were included
    footer = f"---\n*{chunks_included} of {len(chunks)} relevant code sections shown.*\n"
    context_parts.append(footer)

    return "".join(context_parts)
