import httpx
from src.config import settings

class GitHubClient:
    def __init__(self):
        self.headers = {
            "Authorization": f"Bearer {settings.GITHUB_TOKEN}",
            "Accept": "application/vnd.github.v3+json"
        }
        self.base_url = "https://api.github.com"

    async def get_pr_files(self, owner: str, repo: str, pr_number: int):
        """
        Fetches the list of files changed in a PR.
        Returns a list of dicts containing 'filename', 'raw_url', 'patch' (diff).
        """
        url = f"{self.base_url}/repos/{owner}/{repo}/pulls/{pr_number}/files"
        
        async with httpx.AsyncClient() as client:
            response = await client.get(url, headers=self.headers)
            response.raise_for_status()
            return response.json()

    async def get_file_content(self, raw_url: str):
        """
        Fetches the raw content of a file (needed for AST).
        GitHub redirects from github.com/.../raw/... to raw.githubusercontent.com/...
        so we need to follow redirects.
        """
        async with httpx.AsyncClient(follow_redirects=True) as client:
            response = await client.get(raw_url, headers=self.headers)
            response.raise_for_status()
            return response.text

    async def post_comment(self, owner: str, repo: str, pr_number: int, body: str, commit_id: str, path: str, line: int):
        """
        Posts a review comment to a specific line in a PR.
        """
        url = f"{self.base_url}/repos/{owner}/{repo}/pulls/{pr_number}/comments"
        
        payload = {
            "body": body,
            "commit_id": commit_id,  # We need the Latest Commit SHA
            "path": path,
            "line": line,
            "side": "RIGHT" # "RIGHT" means the new code (the addition)
        }
        
        async with httpx.AsyncClient() as client:
            response = await client.post(url, headers=self.headers, json=payload)
            # We don't raise error for 422 (e.g., commenting on a line that didn't change), just log it
            if response.status_code not in [200, 201]:
                print(f"⚠️ Failed to post comment on {path}:{line}. GitHub said: {response.text}")
            else:
                print(f"✅ Posted comment on {path}:{line}")        