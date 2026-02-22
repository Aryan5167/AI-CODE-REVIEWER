import json
import httpx
from openai import AsyncOpenAI
from src.config import settings
from src.llm.base import LLMProvider
from src.review.prompts import REVIEW_SYSTEM_PROMPT, REVIEW_USER_PROMPT_TEMPLATE

class GroqClient(LLMProvider):
    def __init__(self):
        # Use custom httpx client to handle Zscaler/corporate proxy SSL interception.
        # The proxy replaces TLS certs with its own CA which isn't in Python's certifi bundle.
        http_client = httpx.AsyncClient(verify=False)
        self.client = AsyncOpenAI(
            base_url="https://api.groq.com/openai/v1",
            api_key=settings.GROQ_API_KEY,
            http_client=http_client,
        )
        self.model = "llama-3.3-70b-versatile"

    async def analyze_fragment(self, content: str, metadata: dict) -> dict:
        # 1. Format the Prompt
        user_content = REVIEW_USER_PROMPT_TEMPLATE.format(
            title=metadata.get("title", "Unknown PR"),
            description=metadata.get("description", "No description provided"),
            filename=metadata.get("filename", "unknown.py"),
            rag_context=metadata.get("rag_context", ""),
            code_changes=content
        )

        try:
            # 2. Call Groq
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": REVIEW_SYSTEM_PROMPT},
                    {"role": "user", "content": user_content}
                ],
                temperature=0.2,
                response_format={"type": "json_object"}
            )
            
            # 3. Parse Response
            raw_content = response.choices[0].message.content
            # Clean generic markdown wrappers if present
            if "```json" in raw_content:
                raw_content = raw_content.replace("```json", "").replace("```", "")
                
            return json.loads(raw_content)

        except Exception as e:
            print(f"Groq Error: {e}")
            return {"comments": [], "error": str(e)}