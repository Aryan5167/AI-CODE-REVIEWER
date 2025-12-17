# src/review/persistence.py
from src.review.schemas import ReviewComment
from src.review import crud

async def persist_review_results(
    db,
    repo_id: int,
    pr_number: int,
    commit_hash: str,
    filename: str,
    comments: list[ReviewComment],
):
    pr = await crud.get_or_create_pr(
        db=db,
        repo_id=repo_id,
        pr_number=pr_number,
    )

    await crud.create_review_logs(
        db=db,
        pr_id=pr.id,
        commit_hash=commit_hash,
        filename=filename,
        comments=comments,
        tool="hybrid_pipeline",
    )
