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

    RECONCILIATION LOGIC:
    When a repo is registered via /register, it gets platform_repo_id=0
    because we don't know the real ID yet. When the first webhook arrives,
    it has the real platform_repo_id (e.g. 1108788448 from GitHub).

    So the lookup order is:
    1. Try exact match: (platform, platform_repo_id)
    2. Fallback: match by (platform, owner, name) — catches pre-registered repos
       If found, update platform_repo_id to the real one
    3. If neither match, create a new record
    """
    # Step 1: Exact match by platform + platform_repo_id
    if platform_repo_id != 0:
        stmt = select(Repository).where(
            Repository.platform == platform,
            Repository.platform_repo_id == platform_repo_id,
        )
        result = await db.execute(stmt)
        repo = result.scalars().first()
        if repo:
            return repo

    # Step 2: Fallback — match by (platform, owner, name)
    # This catches repos registered via /register with platform_repo_id=0
    stmt = select(Repository).where(
        Repository.platform == platform,
        Repository.owner == owner,
        Repository.name == name,
    )
    result = await db.execute(stmt)
    repo = result.scalars().first()

    if repo:
        # Reconcile: update the platform_repo_id if we now know the real one
        if platform_repo_id != 0 and repo.platform_repo_id != platform_repo_id:
            repo.platform_repo_id = platform_repo_id
            await db.commit()
            await db.refresh(repo)
        return repo

    # Step 3: No match at all — create new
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
