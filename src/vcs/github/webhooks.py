import hmac
import hashlib
from fastapi import HTTPException
from src.config import settings
from src.vcs.base import PRInfo


class GitHubWebhookVerifier:
    """Verifies GitHub webhook signatures using HMAC-SHA256."""

    async def verify(self, payload_body: bytes, signature: str) -> bool:
        if not settings.WEBHOOK_SECRET:
            raise HTTPException(status_code=500, detail="Webhook secret not configured")

        if not signature:
            raise HTTPException(status_code=401, detail="Missing signature header")

        local_signature = "sha256=" + hmac.new(
            key=settings.WEBHOOK_SECRET.encode(),
            msg=payload_body,
            digestmod=hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(local_signature, signature):
            raise HTTPException(status_code=403, detail="Invalid signature")

        return True


class GitHubWebhookParser:
    """Parses GitHub webhook payloads into platform-agnostic PRInfo."""

    RELEVANT_ACTIONS = {"opened", "synchronize", "reopened"}

    def is_relevant_event(self, event_type: str, payload: dict) -> bool:
        if event_type != "pull_request":
            return False
        return payload.get("action") in self.RELEVANT_ACTIONS

    def parse_pr_info(self, payload: dict) -> PRInfo:
        pr = payload["pull_request"]
        repo = payload["repository"]

        return PRInfo(
            number=pr["number"],
            title=pr.get("title", ""),
            description=pr.get("body", "") or "",
            head_sha=pr["head"]["sha"],
            repo_id=repo["id"],
            repo_name=repo["name"],
            owner=repo["owner"]["login"],
            platform="github",
        )
