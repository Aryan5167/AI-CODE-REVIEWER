from fastapi import HTTPException
from src.config import settings
from src.vcs.base import PRInfo


class GitLabWebhookVerifier:
    """
    Verifies GitLab webhook requests using a secret token.
    GitLab sends the token in the X-Gitlab-Token header (plain comparison, not HMAC).
    """

    async def verify(self, payload_body: bytes, token: str) -> bool:
        expected = settings.GITLAB_WEBHOOK_SECRET
        if not expected:
            raise HTTPException(status_code=500, detail="GitLab webhook secret not configured")

        if not token:
            raise HTTPException(status_code=401, detail="Missing X-Gitlab-Token header")

        if token != expected:
            raise HTTPException(status_code=403, detail="Invalid webhook token")

        return True


class GitLabWebhookParser:
    """Parses GitLab webhook payloads into platform-agnostic PRInfo."""

    RELEVANT_ACTIONS = {"open", "update", "reopen"}

    def is_relevant_event(self, event_type: str, payload: dict) -> bool:
        if event_type != "Merge Request Hook":
            return False
        attrs = payload.get("object_attributes", {})
        return attrs.get("action") in self.RELEVANT_ACTIONS

    def parse_pr_info(self, payload: dict) -> PRInfo:
        attrs = payload["object_attributes"]
        project = payload["project"]

        return PRInfo(
            number=attrs["iid"],  # GitLab uses iid (internal ID) for MR numbers
            title=attrs.get("title", ""),
            description=attrs.get("description", "") or "",
            head_sha=attrs["last_commit"]["id"],
            repo_id=project["id"],
            repo_name=project["path"],
            owner=project["namespace"],
            platform="gitlab",
        )
