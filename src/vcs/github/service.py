from src.vcs.base import PRInfo
from src.vcs.github.client import GitHubClient
from src.vcs.github.app import GitHubAppAuth
from src.review.service import run_review_pipeline
from src.review.persistence import persist_review_results
from src.review.schemas import ReviewRequest
from src.review import crud as review_crud
from src.database import AsyncSessionLocal
from src.config import settings
from src.rules.loader import parse_rules_yaml


async def get_github_client(owner: str, repo: str) -> GitHubClient:
    """
    Create a GitHubClient with the appropriate token.
    Uses GitHub App installation tokens if configured, falls back to PAT.
    """
    if settings.GITHUB_APP_ID and settings.GITHUB_APP_PRIVATE_KEY_PATH:
        app_auth = GitHubAppAuth()
        installation_id = await app_auth.get_installation_id_for_repo(owner, repo)
        token = await app_auth.get_installation_token(installation_id)
    else:
        # Fallback to PAT for development
        token = settings.GITHUB_TOKEN
    return GitHubClient(token=token)


async def process_pr_event(pr_info: PRInfo):
    """Process a GitHub PR event using platform-agnostic data."""
    client = await get_github_client(pr_info.owner, pr_info.repo_name)

    try:
        async with AsyncSessionLocal() as db:
            # Step 1: Resolve the repo — maps GitHub's ID to our DB ID
            repo = await review_crud.get_or_create_repo(
                db=db,
                platform=pr_info.platform,
                platform_repo_id=pr_info.repo_id,
                name=pr_info.repo_name,
                owner=pr_info.owner,
            )
            db_repo_id = repo.id  # Our auto-incremented DB primary key

            # Step 2: Idempotency check
            pr_record = await review_crud.get_or_create_pr(
                db=db,
                repo_id=db_repo_id,
                pr_number=pr_info.number,
                title=pr_info.title,
            )

            if pr_record.last_commit_hash == pr_info.head_sha:
                print(f"[GitHub] Commit already reviewed. Skipping PR #{pr_info.number}.")
                return

            # Step 3: Fetch custom rules (once per PR, not per file)
            # Try PR's head first (catches rules added in this PR or its base),
            # then fall back to the repo's default branch.
            parsed_rules = []
            for rules_ref in [pr_info.head_sha, "main"]:
                try:
                    rules_content = await client.get_file_content_by_path(
                        pr_info.owner, pr_info.repo_name,
                        ".reviewbot/rules.yaml", ref=rules_ref
                    )
                    parsed_rules = parse_rules_yaml(rules_content)
                    if parsed_rules:
                        ref_label = "PR head" if rules_ref == pr_info.head_sha else "main"
                        print(f"[GitHub] Loaded {len(parsed_rules)} custom rules from .reviewbot/rules.yaml ({ref_label})")
                        break
                except Exception:
                    continue
            if not parsed_rules:
                print("[GitHub] No .reviewbot/rules.yaml found — skipping custom rules")

            files = await client.get_pr_files(pr_info.owner, pr_info.repo_name, pr_info.number)

            # Fetch existing comments to avoid duplicates across commits
            existing_comments = await client.get_pr_review_comments(
                pr_info.owner, pr_info.repo_name, pr_info.number
            )
            # Build a set of (path, line, body) for dedup
            posted = {(c["path"], c.get("line"), c["body"]) for c in existing_comments}

            for f in files:
                if f.status == "removed":
                    continue

                content = ""
                try:
                    content = await client.get_file_content_by_path(
                        pr_info.owner, pr_info.repo_name, f.filename, ref=pr_info.head_sha
                    )
                except Exception as e:
                    print(f"[GitHub] Could not fetch content for {f.filename}: {e}")

                request = ReviewRequest(
                    pr_id=pr_info.number,
                    filename=f.filename,
                    content=content,
                    diff=f.patch,
                )

                # Pass db_repo_id for RAG, parsed_rules + VCS context for Rules
                comments = await run_review_pipeline(
                    request,
                    repo_id=db_repo_id,
                    parsed_rules=parsed_rules,
                    vcs_client=client,
                    owner=pr_info.owner,
                    repo_name=pr_info.repo_name,
                    head_sha=pr_info.head_sha,
                )

                await persist_review_results(
                    db=db,
                    repo_id=db_repo_id,
                    pr_number=pr_info.number,
                    commit_hash=pr_info.head_sha,
                    filename=f.filename,
                    comments=comments,
                )

                for c in comments:
                    body = f"**[{c.severity.upper()}]** {c.text}"
                    key = (f.filename, c.line, body)
                    if key in posted:
                        print(f"[GitHub] Skipping duplicate comment on {f.filename}:{c.line}")
                        continue
                    await client.post_inline_comment(
                        owner=pr_info.owner,
                        repo=pr_info.repo_name,
                        pr_number=pr_info.number,
                        body=body,
                        commit_id=pr_info.head_sha,
                        path=f.filename,
                        line=c.line,
                    )
                    posted.add(key)

            # Update state after all files processed
            pr_record.last_commit_hash = pr_info.head_sha
            await db.commit()
    finally:
        await client.close()
