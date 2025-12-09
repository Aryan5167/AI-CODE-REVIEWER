from abc import ABC, abstractmethod

class LLMProvider(ABC):
    @abstractmethod
    async def analyze_code(self, code: str, language: str) -> dict:
        """Returns raw JSON/Dict response from LLM"""
        pass