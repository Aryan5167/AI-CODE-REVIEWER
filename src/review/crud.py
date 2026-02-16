from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from src.models import ReviewLog, PullRequest, Repository
from src.review.schemas import ReviewComment

async def get_or_create_pr(
    db: AsyncSession,
    repo_id: int,
    pr_number: int
) -> PullRequest:
    stmt = select(PullRequest).where(
        PullRequest.repo_id == repo_id,
        PullRequest.pr_number == pr_number
    )
    result = await db.execute(stmt)
    pr = result.scalars().first()

    if pr:
        return pr

    # DEV ONLY: ensure repo exists
    repo_stmt = select(Repository).where(Repository.id == repo_id)
    repo_result = await db.execute(repo_stmt)
    repo = repo_result.scalars().first()

    if not repo:
        repo = Repository(
            id=repo_id,
            platform="github",
            platform_repo_id=repo_id,
            name="stub-repo",
            owner="dev",
        )
        db.add(repo)

    pr = PullRequest(
        repo_id=repo_id,
        pr_number=pr_number,
        title="Stub PR"
    )
    db.add(pr)
    await db.commit()
    await db.refresh(pr)

    return pr


async def create_review_logs(
    db: AsyncSession,
    pr_id: int,
    commit_hash: str,
    filename: str,
    comments: list[ReviewComment],
    tool: str,
):
    logs = [
        ReviewLog(
            pr_id=pr_id,
            commit_hash=commit_hash,
            file_path=filename,
            line_number=c.line,
            comment_text=c.text,
            severity=c.severity,
            tool_source=tool,
        )
        for c in comments
    ]
    db.add_all(logs)
    await db.commit()
