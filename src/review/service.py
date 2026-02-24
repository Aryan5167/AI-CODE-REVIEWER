from src.review.pipeline import ReviewPipeline
from src.review.schemas import ReviewRequest, ReviewComment, ReviewResponse
from src.review.analyzers.ast_analyzer import ASTAnalyzer
from src.review.analyzers.llm_analyzer import LLMAnalyzer
from src.review.analyzers.rag_analyzer import RAGAnalyzer
from src.rules.analyzer import RulesAnalyzer
from src.review import persistence # Assuming you have this module for DB saving
from sqlalchemy.ext.asyncio import AsyncSession

# Initialize Pipeline with Analyzers
# ORDER MATTERS for enrichment analyzers (is_enrichment=True):
# The pipeline runs ALL enrichment analyzers BEFORE regular non-blocking ones.
# RAGAnalyzer retrieves codebase context → metadata["rag_context"]
# RulesAnalyzer loads custom rules + sibling context → metadata["rules_context"], metadata["sibling_context"]
# LLMAnalyzer reads all three from metadata when building its prompt.
pipeline = ReviewPipeline(analyzers=[
    ASTAnalyzer(),      # Stage 1: Blocking — catches syntax errors
    RAGAnalyzer(),      # Stage 2a: Enrichment — retrieves codebase context
    RulesAnalyzer(),    # Stage 2a: Enrichment — custom rules + sibling context
    LLMAnalyzer(),      # Stage 2b: Non-blocking — LLM review with full context
])

# Internal helper (Returns List)
async def run_review_pipeline(
    request: ReviewRequest,
    repo_id: int | None = None,
    parsed_rules: list | None = None,
    vcs_client=None,
    owner: str | None = None,
    repo_name: str | None = None,
    head_sha: str | None = None,
) -> list[ReviewComment]:
    metadata = {
        "filename": request.filename,
        "diff": request.diff,
        "title": "GitHub PR Review",
        "description": "Triggered by webhook",
    }
    # Pass repo_id so RAGAnalyzer can retrieve codebase context
    if repo_id:
        metadata["repo_id"] = repo_id
    # Pass rules and VCS context so RulesAnalyzer can enrich the prompt
    if parsed_rules:
        metadata["parsed_rules"] = parsed_rules
    if vcs_client:
        metadata["vcs_client"] = vcs_client
        metadata["owner"] = owner
        metadata["repo_name"] = repo_name
        metadata["head_sha"] = head_sha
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

    # 3. WRAP THE RESULT
    return ReviewResponse(
        status="completed",
        comments=comments
    )
