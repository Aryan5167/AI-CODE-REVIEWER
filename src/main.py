from contextlib import asynccontextmanager
from fastapi import FastAPI
from src.database import engine, Base
from src.models import ReviewLog, Repository, PullRequest # Must import so Base registers them
from src.config import settings
from src.review.router import router as review_router
from src.github.router import router as github_router
# If you have the router ready, import it. If not, comment this line out for now.
# from src.review.router import router as review_router 

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Create tables
    print("🚀 Starting up... Creating Database Tables...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    # Shutdown: Close DB connection
    print("🛑 Shutting down... Closing Database Connection...")
    await engine.dispose()

app = FastAPI(
    title=settings.APP_NAME,
    lifespan=lifespan
)



# Add this line before the health check
app.include_router(review_router, prefix="/api/v1/review", tags=["Review"])
app.include_router(github_router, prefix="/api/v1/github", tags=["GitHub"])

@app.get("/health")
def health_check():
    return {
        "status": "ok", 
        "env": settings.APP_ENV, 
        "llm_provider": settings.LLM_PROVIDER
    }