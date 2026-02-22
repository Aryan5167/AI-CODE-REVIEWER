from functools import lru_cache
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    APP_NAME: str = "AI Code Reviewer"
    APP_ENV: str = "dev"

    DATABASE_URL: str

    # LLM
    LLM_PROVIDER: str
    GROQ_API_KEY: str | None = None
    OPENAI_API_KEY: str | None = None
    OLLAMA_BASE_URL: str = "http://localhost:11434"

    # GitHub App (preferred)
    GITHUB_APP_ID: str | None = None
    GITHUB_APP_PRIVATE_KEY_PATH: str | None = None

    # GitHub PAT (legacy fallback)
    GITHUB_TOKEN: str | None = None

    # GitHub Webhook
    WEBHOOK_SECRET: str | None = None

    # Embeddings
    EMBEDDING_PROVIDER: str = "ollama"  # ollama, openai, voyage
    VOYAGE_API_KEY: str | None = None

    # GitLab
    GITLAB_APP_ID: str | None = None
    GITLAB_APP_SECRET: str | None = None
    GITLAB_WEBHOOK_SECRET: str | None = None

    class Config:
        env_file = ".env"


@lru_cache()
def get_settings():
    return Settings()


settings = get_settings()
