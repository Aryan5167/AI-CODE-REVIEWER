import asyncio
from src.llm.base import LLMProvider

class MockLLMClient(LLMProvider):
    async def analyze_code(self, code: str, language: str) -> dict:
        # Simulate network delay
        await asyncio.sleep(0.1)
        
        # Return dummy data
        return {
            "comments": [
                {
                    "line": 10,
                    "text": "[MOCK] Function is too complex.",
                    "severity": "warning"
                },
                {
                    "line": 25,
                    "text": "[MOCK] Secrets detected (stub).",
                    "severity": "critical"
                }
            ]
        }