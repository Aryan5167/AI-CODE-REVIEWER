from abc import ABC, abstractmethod
from typing import List, Dict, Any
from src.review.schemas import ReviewComment

class BaseAnalyzer(ABC):
    @abstractmethod
    async def analyze(self, content: str, metadata: Dict[str, Any]) -> List[ReviewComment]:
        """
        Analyze code and return a list of comments.
        metadata contains: filename, diff, pr_id, etc.
        """
        pass