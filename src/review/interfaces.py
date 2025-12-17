from typing import List, Dict, Any, Protocol
from src.review.schemas import ReviewComment

class Analyzer(Protocol):
    """
    The Contract: Any tool (AST, LLM, Linter, RAG) must follow this.
    """
    name: str
    is_blocking: bool  # If True, failure here stops the pipeline

    async def analyze(self, content: str, metadata: Dict[str, Any]) -> List[ReviewComment]:
        ...