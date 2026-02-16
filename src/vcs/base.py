from __future__ import annotations
from typing import Protocol, List, Optional
from dataclasses import dataclass


@dataclass
class PRFile:
    """Platform-agnostic representation of a file changed in a PR/MR."""
    filename: str
    status: str  # "added", "modified", "removed", "renamed"
    patch: Optional[str] = None  # unified diff
    raw_url: Optional[str] = None


@dataclass
class PRInfo:
    """Platform-agnostic representation of a pull request / merge request."""
    number: int
    title: str
    description: str
    head_sha: str
    repo_id: int
    repo_name: str
    owner: str  # org or user who owns the repo
    platform: str  # "github" or "gitlab"


class VCSClient(Protocol):
    """
    Protocol for interacting with a VCS platform's API.
    Implementations: GitHubClient, GitLabClient
    """

    async def get_pr_files(self, owner: str, repo: str, pr_number: int) -> List[PRFile]:
        """Fetch the list of files changed in a PR/MR."""
        ...

    async def get_file_content(self, url: str) -> str:
        """Fetch raw file content given a URL."""
        ...

    async def post_inline_comment(
        self,
        owner: str,
        repo: str,
        pr_number: int,
        body: str,
        commit_id: str,
        path: str,
        line: int,
    ) -> None:
        """Post an inline comment on a specific line of a PR/MR."""
        ...

    async def post_summary_comment(
        self,
        owner: str,
        repo: str,
        pr_number: int,
        body: str,
    ) -> None:
        """Post a top-level summary comment on a PR/MR."""
        ...


class WebhookParser(Protocol):
    """
    Protocol for parsing platform-specific webhook payloads into
    platform-agnostic PRInfo.
    """

    def is_relevant_event(self, event_type: str, payload: dict) -> bool:
        """Check if this webhook event should trigger a review."""
        ...

    def parse_pr_info(self, payload: dict) -> PRInfo:
        """Extract PR/MR info from the webhook payload."""
        ...


class WebhookVerifier(Protocol):
    """Protocol for verifying webhook signatures."""

    async def verify(self, payload_body: bytes, signature: str) -> bool:
        """Verify the webhook signature. Raises HTTPException on failure."""
        ...
