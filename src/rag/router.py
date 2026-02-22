"""
RAG API Router — Endpoints for repository indexing.

WHY AN API ENDPOINT:
There are two ways indexing gets triggered:
1. MANUAL: Admin hits this endpoint to do initial indexing of a repo
2. AUTOMATIC: Webhook handler calls the incremental indexer on push

This router handles #1. It's simple on purpose — just takes a repo ID
and kicks off indexing as a background task (so the HTTP response
returns immediately instead of making the caller wait 5+ minutes).

BACKGROUND TASKS:
FastAPI's BackgroundTasks lets us return a 202 Accepted response
immediately, then do the actual work in the background. This is the
same pattern we use for webhook processing — the caller doesn't need
to wait for indexing to complete.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from src.database import get_db
from src.models import Repository
from src.review.crud import get_or_create_repo

router = APIRouter()


class RegisterRequest(BaseModel):
    """Register a repo for indexing. You provide the GitHub/GitLab details."""
    platform: str = "github"  # "github" or "gitlab"
    owner: str               # e.g. "Aryan5167"
    name: str                # e.g. "my-repo"
    branch: str = "main"     # branch to index


class IndexRequest(BaseModel):
    """
    Request body for triggering indexing.

    branch: Which branch to index (defaults to 'main').
    Most repos want to index the default branch since that's
    what represents the current state of the codebase.
    """
    branch: str = "main"


class IndexResponse(BaseModel):
    """Response confirming indexing has started."""
    message: str
    repo_id: int
    repo_name: str
    branch: str


class IndexStatsResponse(BaseModel):
    """Returned when indexing completes synchronously (for testing)."""
    repo_id: int
    stats: dict


async def _run_indexing(repo_id: int, owner: str, name: str, platform: str, branch: str):
    """
    Background task that performs the actual indexing.

    WHY A SEPARATE FUNCTION:
    BackgroundTasks needs a callable. We wrap the indexing logic here
    so errors are caught and logged rather than crashing the server.
    The HTTP response has already been sent by the time this runs.
    """
    from src.database import AsyncSessionLocal
    from src.rag.service import index_github_repo

    try:
        async with AsyncSessionLocal() as db:
            if platform == "github":
                stats = await index_github_repo(db, repo_id, owner, name, branch)
            else:
                # GitLab indexing will be added when we build the GitLab service
                print(f"[RAG] Indexing not yet supported for platform: {platform}")
                return

            print(f"[RAG] Background indexing complete for {owner}/{name}: {stats}")
    except Exception as e:
        # Log but don't crash — the response is already sent
        print(f"[RAG] Background indexing failed for {owner}/{name}: {e}")
        import traceback
        traceback.print_exc()


@router.post("/{repo_id}/index", response_model=IndexResponse, status_code=202)
async def trigger_indexing(
    repo_id: int,
    request: IndexRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    Trigger full repository indexing.

    This is an async operation — it returns immediately with a 202 Accepted
    status, and indexing happens in the background.

    WHY 202 (not 200):
    HTTP 202 means "I accepted your request but haven't finished processing it."
    This is the correct status for async operations. The client knows the
    request was valid and work has started, but shouldn't expect results
    in the response body.
    """
    # Verify the repository exists
    result = await db.execute(select(Repository).where(Repository.id == repo_id))
    repo = result.scalars().first()

    if not repo:
        raise HTTPException(status_code=404, detail=f"Repository with id {repo_id} not found")

    # Queue the indexing as a background task
    background_tasks.add_task(
        _run_indexing,
        repo_id=repo.id,
        owner=repo.owner,
        name=repo.name,
        platform=repo.platform,
        branch=request.branch,
    )

    return IndexResponse(
        message="Indexing started in background",
        repo_id=repo.id,
        repo_name=f"{repo.owner}/{repo.name}",
        branch=request.branch,
    )


@router.post("/register", response_model=IndexResponse, status_code=202)
async def register_and_index(
    request: RegisterRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    Register a repository and trigger initial indexing.

    This is the easiest way to set up a repo:
    1. POST /api/v1/repos/register with owner + name
    2. System creates the repo record and starts indexing
    3. You're done — webhooks will find this repo by platform_repo_id

    NOTE: platform_repo_id is set to 0 initially. When the first webhook
    arrives, it will create a separate record with the real GitHub ID.
    We'll reconcile these later or you can set it manually.
    """
    repo = await get_or_create_repo(
        db=db,
        platform=request.platform,
        platform_repo_id=0,  # Will be updated when first webhook arrives
        name=request.name,
        owner=request.owner,
    )

    background_tasks.add_task(
        _run_indexing,
        repo_id=repo.id,
        owner=repo.owner,
        name=repo.name,
        platform=repo.platform,
        branch=request.branch,
    )

    return IndexResponse(
        message="Repository registered and indexing started",
        repo_id=repo.id,
        repo_name=f"{repo.owner}/{repo.name}",
        branch=request.branch,
    )
