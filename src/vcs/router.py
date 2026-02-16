from fastapi import APIRouter, Request, BackgroundTasks
from src.vcs.factory import get_webhook_parser, get_webhook_verifier

router = APIRouter()


@router.post("/github")
async def github_webhook(request: Request, background_tasks: BackgroundTasks):
    """Handle incoming GitHub App webhook events."""
    payload_body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256", "")

    verifier = get_webhook_verifier("github")
    await verifier.verify(payload_body, signature)

    payload = await request.json()
    event_type = request.headers.get("X-GitHub-Event", "")

    parser = get_webhook_parser("github")
    if not parser.is_relevant_event(event_type, payload):
        return {"status": "ignored"}

    pr_info = parser.parse_pr_info(payload)
    print(f"[GitHub] Queueing review for PR #{pr_info.number} on {pr_info.owner}/{pr_info.repo_name}")

    from src.vcs.github.service import process_pr_event
    background_tasks.add_task(process_pr_event, pr_info)

    return {"status": "queued"}


@router.post("/gitlab")
async def gitlab_webhook(request: Request, background_tasks: BackgroundTasks):
    """Handle incoming GitLab webhook events."""
    payload_body = await request.body()
    token = request.headers.get("X-Gitlab-Token", "")

    verifier = get_webhook_verifier("gitlab")
    await verifier.verify(payload_body, token)

    payload = await request.json()
    event_type = request.headers.get("X-Gitlab-Event", "")

    parser = get_webhook_parser("gitlab")
    if not parser.is_relevant_event(event_type, payload):
        return {"status": "ignored"}

    pr_info = parser.parse_pr_info(payload)
    print(f"[GitLab] Queueing review for MR !{pr_info.number} on {pr_info.owner}/{pr_info.repo_name}")

    from src.vcs.gitlab.service import process_mr_event
    background_tasks.add_task(process_mr_event, pr_info)

    return {"status": "queued"}
