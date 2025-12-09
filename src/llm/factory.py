from src.config import settings
from src.llm.base import LLMProvider
from src.llm.mock_client import MockLLMClient
# from src.llm.groq_client import GroqClient (Uncomment later)

def get_llm_client() -> LLMProvider:
    if settings.LLM_PROVIDER == "mock":
        return MockLLMClient()
    
    if settings.LLM_PROVIDER == "groq":
        # return GroqClient()
        pass

    raise ValueError(f"Unknown LLM Provider: {settings.LLM_PROVIDER}")