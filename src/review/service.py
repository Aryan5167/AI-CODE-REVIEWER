from sqlalchemy.ext.asyncio import AsyncSession
from src.review.schemas import ReviewRequest, ReviewResponse
from src.review.pipeline import ReviewPipeline 
from src.review import crud


pipeline = ReviewPipeline()

async def process_code_review(request: ReviewRequest, db: AsyncSession | None = None) -> ReviewResponse:
    # 1. Prepare Metadata
    metadata = {
        "filename": request.filename,
        "diff": request.diff,
        "title": "API Review Request",
        "description": "Submitted via API"
    }
    
    # 2. Run Pipeline (AST + LLM)
    comments = await pipeline.run(request.content, metadata)
    
    # 3. Save to DB (if db is provided)
    # Note: In real app we fetch real PR ID
    if db:
        print("💾 Saving results to Database...")
        pr = await crud.get_or_create_pr(
            db, 
            repo_id=1, 
            pr_number=request.pr_id, 
            commit_hash="webhook_hash"
        )
        
        await crud.create_review_logs(
            db, 
            pr_id=pr.id, 
            commit_hash="webhook_hash", 
            comments=comments, 
            tool="hybrid_pipeline"
        )
    else:
        print("⚠️ DB Session is None. Skipping database save (Dry Run).")
    
    return ReviewResponse(status="completed", comments=comments)