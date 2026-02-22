from contextlib import asynccontextmanager
from fastapi import FastAPI
from sqlalchemy import text
from src.database import engine, Base
from src.models import ReviewLog, Repository, PullRequest, CodeChunk  # Must import so Base registers them
from src.database import is_sqlite
from src.config import settings
from src.review.router import router as review_router
from src.vcs.router import router as webhook_router
from src.rag.router import router as rag_router
from src.github.router import router as github_router  # Legacy, kept for backward compat


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("Starting up... Creating database tables...")
    async with engine.begin() as conn:
        if not is_sqlite:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
    yield
    print("Shutting down... Closing database connection...")
    await engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    lifespan=lifespan,
)

# New unified webhook router (GitHub App + GitLab)
app.include_router(webhook_router, prefix="/api/v1/webhooks", tags=["Webhooks"])

# Legacy routes (kept during migration, can be removed once GitHub App is live)
app.include_router(github_router, prefix="/api/v1/github", tags=["GitHub (Legacy)"])

# Manual review endpoint
app.include_router(review_router, prefix="/api/v1/review", tags=["Review"])

# RAG indexing endpoints
app.include_router(rag_router, prefix="/api/v1/repos", tags=["RAG"])


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "env": settings.APP_ENV,
        "llm_provider": settings.LLM_PROVIDER,
    }
