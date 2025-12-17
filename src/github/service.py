# src/github/service.py
from src.github.client import GitHubClient
from src.review.service import run_review_pipeline
from src.review.persistence import persist_review_results
from src.review.schemas import ReviewRequest
from src.review import crud as review_crud
from src.database import AsyncSessionLocal

async def process_pr_event(payload: dict):
    client = GitHubClient()

    async with AsyncSessionLocal() as db:
        pr = payload["pull_request"]
        pr_number = pr["number"]
        head_sha = pr["head"]["sha"]

        repo = payload["repository"]
        owner = repo["owner"]["login"]
        repo_name = repo["name"]
        repo_id = repo["id"]

        # ---- IDEMPOTENCY CHECK ----
        pr_record = await review_crud.get_or_create_pr(
            db=db,
            repo_id=repo_id,
            pr_number=pr_number,
        )

        if pr_record.last_commit_hash == head_sha:
            print("⏭️ Commit already reviewed. Skipping.")
            return

        files = await client.get_pr_files(owner, repo_name, pr_number)

        for f in files:
            if f["status"] == "removed":
                continue

            filename = f["filename"]
            diff = f.get("patch")
            content = ""

            if f.get("raw_url"):
                content = await client.get_file_content(f["raw_url"])

            request = ReviewRequest(
                pr_id=pr_number,
                filename=filename,
                content=content,
                diff=diff,
            )

            response = await run_review_pipeline(request)
            comments = response.comments

            await persist_review_results(
                db=db,
                repo_id=repo_id,
                pr_number=pr_number,
                commit_hash=head_sha,
                filename=filename,
                comments=comments,
            )

            for c in comments:
                await client.post_comment(
                    owner=owner,
                    repo=repo_name,
                    pr_number=pr_number,
                    body=f"**[{c.severity.upper()}]** {c.text} 🤖",
                    commit_id=head_sha,
                    path=filename,
                    line=c.line,
                )

        # ---- UPDATE STATE AT END ----
        pr_record.last_commit_hash = head_sha
        await db.commit()
