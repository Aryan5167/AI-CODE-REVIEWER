from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from src.models import ReviewLog, PullRequest, Repository
from src.review.schemas import ReviewComment

async def get_or_create_pr(db: AsyncSession, repo_id: int, pr_number: int, commit_hash: str) -> PullRequest:
    # Check if PR exists
    stmt = select(PullRequest).where(
        PullRequest.repo_id == repo_id,
        PullRequest.pr_number == pr_number
    )
    result = await db.execute(stmt)
    pr = result.scalars().first()

    if not pr:
        # Create Dummy Repo if strictly needed (Quick Fix for Dev)
        # In prod, Repo would strictly exist.
        repo_stmt = select(Repository).where(Repository.id == repo_id)
        repo_check = await db.execute(repo_stmt)
        if not repo_check.scalars().first():
             db.add(Repository(id=repo_id, github_repo_id=12345, name="stub-repo", owner="dev", installation_id=999))
        
        pr = PullRequest(
            repo_id=repo_id, 
            pr_number=pr_number, 
            last_commit_hash=commit_hash,
            title="Stub PR"
        )
        db.add(pr)
        await db.commit()
        await db.refresh(pr)
    
    return pr

async def create_review_logs(db: AsyncSession, pr_id: int, commit_hash: str, comments: list[ReviewComment], tool: str):
    logs = [
        ReviewLog(
            pr_id=pr_id,
            commit_hash=commit_hash,
            file_path="stub_file.py",
            line_number=c.line,
            comment_text=c.text,
            severity=c.severity,
            tool_source=tool
        )
        for c in comments
    ]
    db.add_all(logs)
    await db.commit()