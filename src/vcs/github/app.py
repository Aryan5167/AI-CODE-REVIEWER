import time
import httpx
import jwt
from src.config import settings


class GitHubAppAuth:
    """
    Handles GitHub App authentication:
    1. Generate JWT from App private key
    2. Exchange JWT for installation access token (per-repo)
    3. Cache tokens until expiry
    """

    def __init__(self):
        self.app_id = settings.GITHUB_APP_ID
        self._private_key = self._load_private_key()
        self._token_cache: dict[int, tuple[str, float]] = {}  # installation_id -> (token, expires_at)

    def _load_private_key(self) -> str:
        key_path = settings.GITHUB_APP_PRIVATE_KEY_PATH
        if not key_path:
            raise ValueError("GITHUB_APP_PRIVATE_KEY_PATH not configured")
        with open(key_path, "r") as f:
            return f.read()

    def _generate_jwt(self) -> str:
        """Generate a short-lived JWT for GitHub App authentication."""
        now = int(time.time())
        payload = {
            "iat": now - 60,  # issued at (60s drift allowance)
            "exp": now + (10 * 60),  # expires in 10 minutes (max allowed)
            "iss": self.app_id,
        }
        return jwt.encode(payload, self._private_key, algorithm="RS256")

    async def get_installation_token(self, installation_id: int) -> str:
        """
        Get an installation access token, using cache if still valid.
        Installation tokens last 1 hour; we refresh at 50 minutes.
        """
        cached = self._token_cache.get(installation_id)
        if cached:
            token, expires_at = cached
            if time.time() < expires_at:
                return token

        app_jwt = self._generate_jwt()

        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"https://api.github.com/app/installations/{installation_id}/access_tokens",
                headers={
                    "Authorization": f"Bearer {app_jwt}",
                    "Accept": "application/vnd.github.v3+json",
                },
            )
            resp.raise_for_status()
            data = resp.json()

        token = data["token"]
        # Cache with 50-minute TTL (tokens last 1 hour)
        self._token_cache[installation_id] = (token, time.time() + 3000)
        return token

    async def get_installation_id_for_repo(self, owner: str, repo: str) -> int:
        """Look up the installation ID for a specific repo."""
        app_jwt = self._generate_jwt()

        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"https://api.github.com/repos/{owner}/{repo}/installation",
                headers={
                    "Authorization": f"Bearer {app_jwt}",
                    "Accept": "application/vnd.github.v3+json",
                },
            )
            resp.raise_for_status()
            return resp.json()["id"]
