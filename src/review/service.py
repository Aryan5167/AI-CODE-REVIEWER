from src.review.pipeline import ReviewPipeline
from src.review.schemas import ReviewRequest, ReviewComment, ReviewResponse
from src.review.analyzers.ast_analyzer import ASTAnalyzer
from src.review.analyzers.llm_analyzer import LLMAnalyzer
from src.review import persistence # Assuming you have this module for DB saving
from sqlalchemy.ext.asyncio import AsyncSession

# Initialize Pipeline with Analyzers
pipeline = ReviewPipeline(analyzers=[
    ASTAnalyzer(),
    LLMAnalyzer()
])

# Internal helper (Returns List)
async def run_review_pipeline(request: ReviewRequest) -> list[ReviewComment]:
    metadata = {
        "filename": request.filename,
        "diff": request.diff,
        "title": "GitHub PR Review",
        "description": "Triggered by webhook",
    }
    return await pipeline.run(request.content, metadata)

# Public Service Function (Returns Object)
async def process_code_review(request: ReviewRequest, db: AsyncSession = None) -> ReviewResponse:
    # 1. Run the Pipeline
    comments = await run_review_pipeline(request)
    
    # 2. Persist (Optional)
    if db:
        # Note: You might need to adjust arguments based on your persistence logic
        # For now, we just pass the comments if needed, or skip persistence here 
        # since webhooks handle their own persistence.
        pass 
    
    # 3. WRAP THE RESULT <--- THIS FIXES YOUR ERROR
    return ReviewResponse(
        status="completed", 
        comments=comments
    )