"""Authentication providers for GitHub (PAT and GitHub App JWT/installation tokens)."""

from __future__ import annotations

import asyncio
import os
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path

import httpx
import jwt

from gh_iac.core.config import AuthConfig
from gh_iac.core.secrets import SecretString

_TOKEN_REFRESH_BUFFER_SECONDS = 60


class AuthError(Exception):
    """Raised when credentials are missing, invalid, or cannot be exchanged."""


class AuthProvider(ABC):
    """Abstract base class for GitHub authentication adapters."""

    @abstractmethod
    async def get_token(self, client: httpx.AsyncClient) -> SecretString:
        """Return a valid bearer token for GitHub API requests."""


class PATAuthProvider(AuthProvider):
    """Personal Access Token (Fine-grained or Classic) resolved from an environment variable."""

    def __init__(self, token_env: str = "GITHUB_TOKEN") -> None:
        self.token_env = token_env.removeprefix("env:")

    async def get_token(self, client: httpx.AsyncClient) -> SecretString:
        _ = client
        raw = os.environ.get(self.token_env, "").strip()
        if not raw:
            raise AuthError(
                f"Missing GitHub token in environment variable '{self.token_env}'."
            )
        return SecretString(raw)


class GitHubAppAuthProvider(AuthProvider):
    """GitHub App authentication with RS256 JWT signing and installation token rotation."""

    def __init__(
        self,
        *,
        app_id: int,
        installation_id: int,
        api_url: str = "https://api.github.com",
        private_key_path: str | None = None,
        private_key_env: str | None = None,
    ) -> None:
        self.app_id = app_id
        self.installation_id = installation_id
        self.api_url = api_url.rstrip("/")
        self.private_key_path = private_key_path
        self.private_key_env = private_key_env
        self._cached_token: SecretString | None = None
        self._expires_at: float = 0.0
        self._lock = asyncio.Lock()

    def _load_private_key(self) -> str:
        if self.private_key_env:
            env_name = self.private_key_env.removeprefix("env:")
            pem = os.environ.get(env_name, "").strip()
            if not pem:
                raise AuthError(
                    f"Missing GitHub App private key in environment variable '{env_name}'."
                )
            return pem

        if self.private_key_path:
            path = Path(self.private_key_path)
            if not path.is_file():
                raise AuthError(f"GitHub App private key file not found: {path}")
            return path.read_text(encoding="utf-8")

        raise AuthError(
            "GitHub App auth requires either 'private_key_path' or 'private_key_env'."
        )

    def create_jwt(self, *, now: int | None = None) -> str:
        """Sign a short-lived RS256 JWT for GitHub App authentication (valid 9 minutes)."""
        issued_at = (now if now is not None else int(time.time())) - 60
        payload = {
            "iat": issued_at,
            "exp": issued_at + (9 * 60),
            "iss": str(self.app_id),
        }
        pem = self._load_private_key()
        return jwt.encode(payload, pem, algorithm="RS256")

    async def get_token(self, client: httpx.AsyncClient) -> SecretString:
        now = time.time()
        if (
            self._cached_token is not None
            and now < (self._expires_at - _TOKEN_REFRESH_BUFFER_SECONDS)
        ):
            return self._cached_token

        async with self._lock:
            # Double-check after acquiring lock
            now = time.time()
            if (
                self._cached_token is not None
                and now < (self._expires_at - _TOKEN_REFRESH_BUFFER_SECONDS)
            ):
                return self._cached_token

            app_jwt = await asyncio.to_thread(self.create_jwt)
            url = f"{self.api_url}/app/installations/{self.installation_id}/access_tokens"
            response = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {app_jwt}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
            )
            if response.status_code >= 400:
                raise AuthError(
                    f"Failed to obtain GitHub App installation token "
                    f"(HTTP {response.status_code})."
                )

            body = response.json()
            token = body.get("token")
            expires_at_str = body.get("expires_at")
            if not token:
                raise AuthError("GitHub App token response did not include 'token'.")

            if expires_at_str:
                dt = datetime.fromisoformat(expires_at_str.replace("Z", "+00:00"))
                self._expires_at = dt.astimezone(timezone.utc).timestamp()
            else:
                self._expires_at = time.time() + 3600

            self._cached_token = SecretString(token)
            return self._cached_token


def build_auth_provider(config: AuthConfig, *, api_url: str) -> AuthProvider:
    """Instantiate the configured `AuthProvider` from `AuthConfig`."""
    if config.method == "pat":
        return PATAuthProvider(token_env=config.token_env)
    if config.method == "github_app":
        if config.app_id is None or config.installation_id is None:
            raise AuthError("github_app auth requires both 'app_id' and 'installation_id'.")
        return GitHubAppAuthProvider(
            app_id=config.app_id,
            installation_id=config.installation_id,
            api_url=api_url,
            private_key_path=config.private_key_path,
            private_key_env=config.private_key_env,
        )
    raise AuthError(f"Unsupported auth method: {config.method}")
