from abc import ABC, abstractmethod

class LLMProvider(ABC):
    @abstractmethod
    async def analyze_fragment(self, content: str, metadata: dict) -> dict:
        """Returns raw JSON/Dict response from LLM"""
        pass