from src.github.client import GitHubClient
from src.review.service import process_code_review
from src.review.schemas import ReviewRequest
# We need a dummy DB session or handle DB differently in background tasks
# For now, we will Mock the DB dependency to keep it simple, 
# or you can assume no DB writes are needed for the demo yet.

async def process_pr_event(payload: dict):
    client = GitHubClient()
    
    pr = payload.get("pull_request")
    pr_number = pr.get("number")
    # Get the latest commit SHA (Head SHA) - CRITICAL for posting comments
    head_sha = pr.get("head", {}).get("sha")
    
    repo = payload.get("repository")
    owner = repo.get("owner", {}).get("login")
    repo_name = repo.get("name")
    
    print(f"📥 Fetching files for {owner}/{repo_name} PR #{pr_number}...")
    files = await client.get_pr_files(owner, repo_name, pr_number)
    
    for file_data in files:
        filename = file_data.get("filename")
        status = file_data.get("status")
        raw_url = file_data.get("raw_url")
        diff = file_data.get("patch")
        
        if status == "removed":
            continue
            
        content = ""
        if raw_url:
            content = await client.get_file_content(raw_url)
            
        # Run Pipeline
        request = ReviewRequest(
            pr_id=pr_number,
            filename=filename,
            content=content,
            diff=diff
        )
        
        # Run analysis (db=None for now)
        response = await process_code_review(request, db=None)
        
        # --- NEW: POST COMMENTS TO GITHUB ---
        if response.comments:
            print(f"📝 Posting {len(response.comments)} comments to GitHub...")
            for comment in response.comments:
                await client.post_comment(
                    owner=owner,
                    repo=repo_name,
                    pr_number=pr_number,
                    body=f"**[{comment.severity.upper()}]** {comment.text} 🤖",
                    commit_id=head_sha,
                    path=filename,
                    line=comment.line
                )