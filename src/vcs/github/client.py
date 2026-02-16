import asyncio
from typing import List
import httpx
from src.vcs.base import PRFile


class GitHubClient:
    """GitHub API client implementing the VCSClient protocol."""

    def __init__(self, token: str):
        self.base_url = "https://api.github.com"
        self.client = httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {token}",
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
                print(f"[GitHub] Rate-limited. Retrying in {retry_after}s")
                await asyncio.sleep(retry_after)
                backoff *= 2
                continue

            resp.raise_for_status()

        raise RuntimeError("GitHub API failed after retries")

    async def get_pr_files(self, owner: str, repo: str, pr_number: int) -> List[PRFile]:
        url = f"{self.base_url}/repos/{owner}/{repo}/pulls/{pr_number}/files"
        resp = await self._request_with_retry("GET", url)
        raw_files = resp.json()

        return [
            PRFile(
                filename=f["filename"],
                status=f["status"],
                patch=f.get("patch"),
                raw_url=f.get("raw_url"),
            )
            for f in raw_files
        ]

    async def get_file_content(self, url: str) -> str:
        resp = await self._request_with_retry("GET", url, follow_redirects=True)
        return resp.text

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
        url = f"{self.base_url}/repos/{owner}/{repo}/pulls/{pr_number}/comments"
        payload = {
            "body": body,
            "commit_id": commit_id,
            "path": path,
            "line": line,
            "side": "RIGHT",
        }
        try:
            await self._request_with_retry("POST", url, json=payload)
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 422:
                print(f"[GitHub] Could not post comment on {path}:{line} (422)")
            else:
                raise

    async def post_summary_comment(
        self,
        owner: str,
        repo: str,
        pr_number: int,
        body: str,
    ) -> None:
        url = f"{self.base_url}/repos/{owner}/{repo}/issues/{pr_number}/comments"
        await self._request_with_retry("POST", url, json={"body": body})

    async def close(self):
        await self.client.aclose()
