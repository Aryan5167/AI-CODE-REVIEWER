import asyncio
from typing import List
import httpx
from src.vcs.base import PRFile


class GitHubClient:
    """GitHub API client implementing the VCSClient protocol."""

    def __init__(self, token: str):
        self.base_url = "https://api.github.com"
        from src.config import settings
        # verify=False only in dev — handles Zscaler/corporate proxy SSL interception.
        # In production (APP_ENV != "dev") SSL verification is always on.
        verify_ssl = settings.APP_ENV != "dev"
        self.client = httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github.v3+json",
            },
            timeout=20,
            verify=verify_ssl,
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

    async def get_pr_review_comments(
        self, owner: str, repo: str, pr_number: int
    ) -> list[dict]:
        """Fetch all existing inline review comments on a PR for deduplication."""
        url = f"{self.base_url}/repos/{owner}/{repo}/pulls/{pr_number}/comments?per_page=100"
        resp = await self._request_with_retry("GET", url)
        return resp.json()

    async def post_summary_comment(
        self,
        owner: str,
        repo: str,
        pr_number: int,
        body: str,
    ) -> None:
        url = f"{self.base_url}/repos/{owner}/{repo}/issues/{pr_number}/comments"
        await self._request_with_retry("POST", url, json={"body": body})

    async def get_repo_tree(self, owner: str, repo: str, branch: str = "main") -> List[dict]:
        """
        Fetch the full file tree for a repo using GitHub's Git Trees API.

        Returns a list of dicts like: [{"path": "src/main.py", "url": "https://..."}]
        Only returns blobs (files), not trees (directories).

        WHY THIS APPROACH:
        The Git Trees API with recursive=1 returns the entire repo structure
        in a single API call. Without this, you'd need to walk directories
        one by one (N API calls for N directories). For a repo with 100 files
        across 20 directories, that's 1 call vs 20.
        """
        url = f"{self.base_url}/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"
        resp = await self._request_with_retry("GET", url)
        data = resp.json()

        return [
            {"path": item["path"], "url": item["url"]}
            for item in data.get("tree", [])
            if item["type"] == "blob"  # Only files, not directories
        ]

    async def get_file_content_by_path(
        self, owner: str, repo: str, path: str, ref: str = "main"
    ) -> str:
        """
        Fetch a file's content by its path in the repo.

        Uses the Contents API which returns base64-encoded content.
        For files under 1MB, this is simpler than using the raw_url approach.
        """
        import base64
        url = f"{self.base_url}/repos/{owner}/{repo}/contents/{path}?ref={ref}"
        resp = await self._request_with_retry("GET", url)
        data = resp.json()

        if data.get("encoding") == "base64":
            return base64.b64decode(data["content"]).decode("utf-8")
        return data.get("content", "")

    async def close(self):
        await self.client.aclose()
