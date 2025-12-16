from sqlalchemy.ext.asyncio import AsyncSession
from src.review.schemas import ReviewRequest, ReviewResponse
from src.review.pipeline import ReviewPipeline 
from src.review import crud


pipeline = ReviewPipeline()

async def process_code_review(request: ReviewRequest, db: AsyncSession) -> ReviewResponse:
    # 1. Prepare Metadata
    metadata = {
        "filename": request.filename,
        "diff": request.diff,
        "title": "API Review Request",
        "description": "Submitted via API"
    }
    
    # 2. Run Pipeline (AST + LLM)
    comments = await pipeline.run(request.content, metadata)
    
    # 3. Save to DB (Assuming mock PR #1 exists)
    # Note: In real app we fetch real PR ID
    await crud.create_review_logs(
        db, 
        pr_id=request.pr_id, 
        commit_hash="pipeline_test", 
        comments=comments, 
        tool="hybrid_pipeline"
    )
    
    return ReviewResponse(status="completed", comments=comments)