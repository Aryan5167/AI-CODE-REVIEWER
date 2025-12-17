# src/github/client.py
import httpx
import asyncio
from src.config import settings

class GitHubClient:
    def __init__(self):
        self.base_url = "https://api.github.com"
        self.client = httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {settings.GITHUB_TOKEN}",
                "Accept": "application/vnd.github.v3+json",
            },
            timeout=20,
        )

    async def _request_with_retry(self, method: str, url: str, **kwargs):
        retries = 3
        backoff = 1

        for _ in range(retries):
            resp = await self.client.request(method, url, **kwargs)

            if resp.status_code < 400:
                return resp

            if resp.status_code in (403, 429):
                retry_after = int(resp.headers.get("Retry-After", backoff))
                print(f"⏳ GitHub rate-limited. Retrying in {retry_after}s")
                await asyncio.sleep(retry_after)
                backoff *= 2
                continue

            resp.raise_for_status()

        raise RuntimeError("GitHub API failed after retries")

    async def get_pr_files(self, owner: str, repo: str, pr_number: int):
        url = f"{self.base_url}/repos/{owner}/{repo}/pulls/{pr_number}/files"
        return (await self._request_with_retry("GET", url)).json()

    async def get_file_content(self, raw_url: str):
        return (await self._request_with_retry("GET", raw_url, follow_redirects=True)).text

    async def post_comment(
        self,
        owner: str,
        repo: str,
        pr_number: int,
        body: str,
        commit_id: str,
        path: str,
        line: int,
    ):
        url = f"{self.base_url}/repos/{owner}/{repo}/pulls/{pr_number}/comments"
        payload = {
            "body": body,
            "commit_id": commit_id,
            "path": path,
            "line": line,
            "side": "RIGHT",
        }

        await self._request_with_retry("POST", url, json=payload)
