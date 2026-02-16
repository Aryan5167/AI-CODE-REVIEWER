"""
GitLab OAuth Application flow.

GitLab doesn't have a "GitHub App" equivalent. Instead:
1. Register an OAuth Application on GitLab
2. Users authorize via OAuth2 flow → get access token
3. Use access token to register webhooks on their projects via API
4. Use access token for API calls on their behalf

This module handles the OAuth flow. The webhook registration
happens after the user completes authorization.
"""

import httpx
from src.config import settings


GITLAB_BASE_URL = "https://gitlab.com"


def get_authorization_url(redirect_uri: str, state: str) -> str:
    """Generate the OAuth authorization URL for GitLab."""
    return (
        f"{GITLAB_BASE_URL}/oauth/authorize"
        f"?client_id={settings.GITLAB_APP_ID}"
        f"&redirect_uri={redirect_uri}"
        f"&response_type=code"
        f"&state={state}"
        f"&scope=api"
    )


async def exchange_code_for_token(code: str, redirect_uri: str) -> dict:
    """Exchange an authorization code for an access token."""
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{GITLAB_BASE_URL}/oauth/token",
            data={
                "client_id": settings.GITLAB_APP_ID,
                "client_secret": settings.GITLAB_APP_SECRET,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
        )
        resp.raise_for_status()
        return resp.json()  # Contains access_token, refresh_token, etc.


async def register_webhook_on_project(
    project_id: int, token: str, webhook_url: str
) -> dict:
    """Register a webhook on a GitLab project using the user's access token."""
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{GITLAB_BASE_URL}/api/v4/projects/{project_id}/hooks",
            headers={"PRIVATE-TOKEN": token},
            json={
                "url": webhook_url,
                "merge_requests_events": True,
                "push_events": False,
                "token": settings.GITLAB_WEBHOOK_SECRET,
            },
        )
        resp.raise_for_status()
        return resp.json()
