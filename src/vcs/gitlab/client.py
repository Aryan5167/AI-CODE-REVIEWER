import asyncio
from typing import List
from urllib.parse import quote
import httpx
from src.vcs.base import PRFile


class GitLabClient:
    """GitLab API client implementing the VCSClient protocol."""

    def __init__(self, token: str, base_url: str = "https://gitlab.com"):
        self.base_url = f"{base_url}/api/v4"
        self.client = httpx.AsyncClient(
            headers={
                "PRIVATE-TOKEN": token,
                "Content-Type": "application/json",
            },
            timeout=20,
        )

    def _project_path(self, owner: str, repo: str) -> str:
        """URL-encode the project path (owner/repo)."""
        return quote(f"{owner}/{repo}", safe="")

    async def _request_with_retry(self, method: str, url: str, **kwargs):
        retries = 3
        backoff = 1

        for _ in range(retries):
            resp = await self.client.request(method, url, **kwargs)

            if resp.status_code < 400:
                return resp

            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", backoff))
                print(f"[GitLab] Rate-limited. Retrying in {retry_after}s")
                await asyncio.sleep(retry_after)
                backoff *= 2
                continue

            resp.raise_for_status()

        raise RuntimeError("GitLab API failed after retries")

    async def get_pr_files(self, owner: str, repo: str, pr_number: int) -> List[PRFile]:
        """Fetch changed files for a merge request."""
        project = self._project_path(owner, repo)
        url = f"{self.base_url}/projects/{project}/merge_requests/{pr_number}/diffs"
        resp = await self._request_with_retry("GET", url)
        raw_diffs = resp.json()

        files = []
        for d in raw_diffs:
            if d.get("deleted_file"):
                status = "removed"
            elif d.get("new_file"):
                status = "added"
            elif d.get("renamed_file"):
                status = "renamed"
            else:
                status = "modified"

            files.append(
                PRFile(
                    filename=d["new_path"],
                    status=status,
                    patch=d.get("diff"),
                    raw_url=None,  # GitLab doesn't provide raw_url in diff response
                )
            )
        return files

    async def get_file_content(self, url: str) -> str:
        """Fetch raw file content. For GitLab, we build the URL from project + path + ref."""
        resp = await self._request_with_retry("GET", url)
        return resp.text

    async def get_file_content_by_path(
        self, owner: str, repo: str, file_path: str, ref: str
    ) -> str:
        """Fetch raw file content using project path, file path, and ref (branch/sha)."""
        project = self._project_path(owner, repo)
        encoded_path = quote(file_path, safe="")
        url = f"{self.base_url}/projects/{project}/repository/files/{encoded_path}/raw?ref={ref}"
        resp = await self._request_with_retry("GET", url)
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
        """Post an inline discussion on a merge request diff."""
        project = self._project_path(owner, repo)
        url = f"{self.base_url}/projects/{project}/merge_requests/{pr_number}/discussions"
        payload = {
            "body": body,
            "position": {
                "base_sha": commit_id,
                "start_sha": commit_id,
                "head_sha": commit_id,
                "position_type": "text",
                "new_path": path,
                "new_line": line,
            },
        }
        try:
            await self._request_with_retry("POST", url, json=payload)
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 400:
                print(f"[GitLab] Could not post comment on {path}:{line} (400)")
            else:
                raise

    async def post_summary_comment(
        self,
        owner: str,
        repo: str,
        pr_number: int,
        body: str,
    ) -> None:
        """Post a general note on a merge request."""
        project = self._project_path(owner, repo)
        url = f"{self.base_url}/projects/{project}/merge_requests/{pr_number}/notes"
        await self._request_with_retry("POST", url, json={"body": body})

    async def close(self):
        await self.client.aclose()
