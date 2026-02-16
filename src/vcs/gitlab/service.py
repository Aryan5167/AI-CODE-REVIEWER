from src.vcs.base import PRInfo
from src.vcs.gitlab.client import GitLabClient
from src.review.service import run_review_pipeline
from src.review.persistence import persist_review_results
from src.review.schemas import ReviewRequest
from src.review import crud as review_crud
from src.database import AsyncSessionLocal
from src.config import settings


async def get_gitlab_client() -> GitLabClient:
    """Create a GitLab client. Uses OAuth token or PAT."""
    # For now, use a static token from config.
    # OAuth flow will be added when building the dashboard.
    token = settings.GITLAB_APP_SECRET
    if not token:
        raise ValueError("GITLAB_APP_SECRET (token) not configured")
    return GitLabClient(token=token)


async def process_mr_event(pr_info: PRInfo):
    """Process a GitLab MR event using platform-agnostic data."""
    client = await get_gitlab_client()

    try:
        async with AsyncSessionLocal() as db:
            # Idempotency check
            pr_record = await review_crud.get_or_create_pr(
                db=db,
                repo_id=pr_info.repo_id,
                pr_number=pr_info.number,
            )

            if pr_record.last_commit_hash == pr_info.head_sha:
                print(f"[GitLab] Commit already reviewed. Skipping MR !{pr_info.number}.")
                return

            files = await client.get_pr_files(pr_info.owner, pr_info.repo_name, pr_info.number)

            for f in files:
                if f.status == "removed":
                    continue

                # GitLab doesn't give raw_url in diff, fetch by path + ref
                content = await client.get_file_content_by_path(
                    owner=pr_info.owner,
                    repo=pr_info.repo_name,
                    file_path=f.filename,
                    ref=pr_info.head_sha,
                )

                request = ReviewRequest(
                    pr_id=pr_info.number,
                    filename=f.filename,
                    content=content,
                    diff=f.patch,
                )

                comments = await run_review_pipeline(request)

                await persist_review_results(
                    db=db,
                    repo_id=pr_info.repo_id,
                    pr_number=pr_info.number,
                    commit_hash=pr_info.head_sha,
                    filename=f.filename,
                    comments=comments,
                )

                for c in comments:
                    await client.post_inline_comment(
                        owner=pr_info.owner,
                        repo=pr_info.repo_name,
                        pr_number=pr_info.number,
                        body=f"**[{c.severity.upper()}]** {c.text}",
                        commit_id=pr_info.head_sha,
                        path=f.filename,
                        line=c.line,
                    )

            # Update state
            pr_record.last_commit_hash = pr_info.head_sha
            await db.commit()
    finally:
        await client.close()
