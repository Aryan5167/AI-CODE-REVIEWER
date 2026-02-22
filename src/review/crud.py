from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from src.models import ReviewLog, PullRequest, Repository
from src.review.schemas import ReviewComment

async def get_or_create_repo(
    db: AsyncSession,
    platform: str,
    platform_repo_id: int,
    name: str,
    owner: str,
) -> Repository:
    """
    Look up a repo by (platform, platform_repo_id). Create if it doesn't exist.
    Returns the Repository with the correct auto-incremented DB id.
    """
    stmt = select(Repository).where(
        Repository.platform == platform,
        Repository.platform_repo_id == platform_repo_id,
    )
    result = await db.execute(stmt)
    repo = result.scalars().first()

    if repo:
        return repo

    repo = Repository(
        platform=platform,
        platform_repo_id=platform_repo_id,
        name=name,
        owner=owner,
    )
    db.add(repo)
    await db.commit()
    await db.refresh(repo)
    return repo


async def get_or_create_pr(
    db: AsyncSession,
    repo_id: int,
    pr_number: int,
    title: str = "",
) -> PullRequest:
    stmt = select(PullRequest).where(
        PullRequest.repo_id == repo_id,
        PullRequest.pr_number == pr_number
    )
    result = await db.execute(stmt)
    pr = result.scalars().first()

    if pr:
        return pr

    pr = PullRequest(
        repo_id=repo_id,
        pr_number=pr_number,
        title=title,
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
