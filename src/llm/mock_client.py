import asyncio
from src.llm.base import LLMProvider

class MockLLMClient(LLMProvider):
    async def analyze_fragment(self, content: str, metadata: dict) -> dict:
        await asyncio.sleep(0.1)
        return {
            "comments": [
                {
                    "line": 10,
                    "text": f"[MOCK] Reviewing {metadata.get('filename')}: Logic is too complex.",
                    "severity": "warning"
                }
            ]
        }