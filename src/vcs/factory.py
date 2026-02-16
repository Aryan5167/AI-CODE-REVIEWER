from src.vcs.base import WebhookParser, WebhookVerifier
from src.vcs.github.webhooks import GitHubWebhookParser, GitHubWebhookVerifier


def get_webhook_parser(platform: str) -> WebhookParser:
    if platform == "github":
        return GitHubWebhookParser()
    if platform == "gitlab":
        from src.vcs.gitlab.webhooks import GitLabWebhookParser
        return GitLabWebhookParser()
    raise ValueError(f"Unknown platform: {platform}")


def get_webhook_verifier(platform: str) -> WebhookVerifier:
    if platform == "github":
        return GitHubWebhookVerifier()
    if platform == "gitlab":
        from src.vcs.gitlab.webhooks import GitLabWebhookVerifier
        return GitLabWebhookVerifier()
    raise ValueError(f"Unknown platform: {platform}")
