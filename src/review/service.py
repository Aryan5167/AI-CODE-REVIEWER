from sqlalchemy.ext.asyncio import AsyncSession
from src.review.schemas import ReviewRequest, ReviewResponse, ReviewComment
from src.llm.factory import get_llm_client
from src.review import crud

async def process_code_review(request: ReviewRequest, db: AsyncSession) -> ReviewResponse:
    # 1. Get Client
    # using factroy method to delegate the creation of the LLM client
    llm = get_llm_client()
    
    # 1. Prepare Metadata (In the future, fetch this from DB/GitHub)
    metadata = {
        "filename": request.filename,
        "title": "Manual Test PR",
        "description": "User submitted code via API"
    }
    
    # 2. Prefer Diff if available, else Content
    target_content = request.diff if request.diff else request.content

    # 3. Call LLM
    raw_response = await llm.analyze_fragment(target_content, metadata)
    
    # 4. Process Response
    comments = [ReviewComment(**c) for c in raw_response.get("comments", [])]
    
    # 5. Save to DB
    # We create a dummy PR record to link these logs to
    pr = await crud.get_or_create_pr(db, repo_id=1, pr_number=request.pr_id, commit_hash="stub_hash")
    
    await crud.create_review_logs(
        db, 
        pr_id=pr.id, 
        commit_hash="stub_hash", 
        comments=comments, 
        tool="mock_llm"
    )
    
    return ReviewResponse(status="completed", comments=comments)