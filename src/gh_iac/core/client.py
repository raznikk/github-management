"""Hybrid async GitHub client (GraphQL-first, REST-fallback) with rate-limit resilience."""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from gh_iac.core.auth import AuthProvider, build_auth_provider
from gh_iac.core.config import ProjectConfig, TargetConfig
from gh_iac.core.secrets import mask_secrets

_DEFAULT_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "gh-iac/0.1.0",
}


class GitHubAPIError(Exception):
    """Raised when a GitHub REST or GraphQL API request fails."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        self.status_code = status_code
        super().__init__(message)


class RateLimitExceededError(GitHubAPIError):
    """Raised when rate-limit retries are exhausted."""


class GraphQLError(GitHubAPIError):
    """Raised when a GraphQL response contains top-level `errors`."""

    def __init__(self, errors: list[dict[str, Any]]) -> None:
        self.errors = errors
        messages = "; ".join(str(e.get("message", e)) for e in errors)
        super().__init__(f"GraphQL error: {messages}")


@dataclass
class RateLimitInfo:
    """Latest observed GitHub REST or GraphQL rate-limit budget."""

    limit: int | None = None
    remaining: int | None = None
    reset_at: float | None = None
    last_cost: int | None = None


def resolve_graphql_url(api_url: str) -> str:
    """Derive the GraphQL endpoint URL from a GHEC or GHES REST base URL."""
    base = api_url.rstrip("/")
    if base.endswith("/api/v3"):
        return f"{base[:-len('/api/v3')]}/api/graphql"
    return f"{base}/graphql"


class GitHubClient:
    """Async GitHub client supporting GHEC, GHES, custom CA/proxy, and rate-limit backoff."""

    def __init__(
        self,
        *,
        target: TargetConfig,
        auth: AuthProvider,
        max_retries: int = 4,
        base_backoff: float = 0.5,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_url = target.api_url.rstrip("/")
        self.graphql_url = resolve_graphql_url(self.api_url)
        self.auth = auth
        self.max_retries = max_retries
        self.base_backoff = base_backoff
        self.rate_limit = RateLimitInfo()

        verify: bool | str = target.ca_bundle if target.ca_bundle else True
        self._http = httpx.AsyncClient(
            base_url=self.api_url,
            headers=dict(_DEFAULT_HEADERS),
            timeout=timeout,
            verify=verify,
            proxy=target.proxy,
            transport=transport,
        )

    async def __aenter__(self) -> GitHubClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    @classmethod
    def from_project(
        cls,
        project: ProjectConfig,
        *,
        mock_override: bool = False,
        mock_state_file: Path | None = None,
    ) -> GitHubClient:
        """Create a `GitHubClient` from `ProjectConfig`, auto-wiring `--mock` transport."""
        use_mock = mock_override or project.target.mock
        if use_mock:
            from gh_iac.mock.transport import MockAuthProvider, MockGitHubTransport

            return cls(
                target=project.target,
                auth=MockAuthProvider(),
                transport=MockGitHubTransport(state_file=mock_state_file),
            )
        auth = build_auth_provider(project.auth, api_url=project.target.api_url)
        return cls(target=project.target, auth=auth)

    def _update_rest_rate_limit(self, headers: httpx.Headers) -> None:
        try:
            if "x-ratelimit-limit" in headers:
                self.rate_limit.limit = int(headers["x-ratelimit-limit"])
            if "x-ratelimit-remaining" in headers:
                self.rate_limit.remaining = int(headers["x-ratelimit-remaining"])
            if "x-ratelimit-reset" in headers:
                self.rate_limit.reset_at = float(headers["x-ratelimit-reset"])
        except ValueError:
            pass

    def _update_graphql_rate_limit(self, payload: dict[str, Any]) -> None:
        data = payload.get("data")
        if not isinstance(data, dict):
            return
        rl = data.get("rateLimit")
        if not isinstance(rl, dict):
            return
        if "limit" in rl and rl["limit"] is not None:
            self.rate_limit.limit = int(rl["limit"])
        if "remaining" in rl and rl["remaining"] is not None:
            self.rate_limit.remaining = int(rl["remaining"])
        if "cost" in rl and rl["cost"] is not None:
            self.rate_limit.last_cost = int(rl["cost"])

    def _is_rate_limited(self, response: httpx.Response) -> bool:
        if response.status_code == 429:
            return True
        if response.status_code == 403:
            if response.headers.get("x-ratelimit-remaining") == "0":
                return True
            if "retry-after" in response.headers:
                return True
            text_lower = response.text.lower()
            if "secondary rate limit" in text_lower or "rate limit exceeded" in text_lower:
                return True
        return False

    def _compute_retry_delay(self, response: httpx.Response, attempt: int) -> float:
        retry_after = response.headers.get("retry-after")
        if retry_after is not None:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                pass

        reset_header = response.headers.get("x-ratelimit-reset")
        if reset_header is not None and response.headers.get("x-ratelimit-remaining") == "0":
            try:
                wait = float(reset_header) - time.time()
                if wait > 0:
                    return min(wait, 60.0)
            except ValueError:
                pass

        jitter = random.uniform(0.0, self.base_backoff)
        return float(self.base_backoff * (2**attempt) + jitter)

    async def _send_with_retry(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        for attempt in range(self.max_retries + 1):
            token = await self.auth.get_token(self._http)
            req_headers = {"Authorization": f"Bearer {token.get_secret_value()}"}
            if headers:
                req_headers.update(headers)

            response = await self._http.request(
                method,
                url,
                params=params,
                json=json,
                headers=req_headers,
            )
            self._update_rest_rate_limit(response.headers)

            if self._is_rate_limited(response):
                if attempt >= self.max_retries:
                    raise RateLimitExceededError(
                        f"GitHub rate limit exceeded after {self.max_retries + 1} attempts "
                        f"(HTTP {response.status_code}).",
                        status_code=response.status_code,
                    )
                delay = self._compute_retry_delay(response, attempt)
                await asyncio.sleep(delay)
                continue

            if response.status_code >= 400:
                safe_body = mask_secrets(response.text, [token])
                raise GitHubAPIError(
                    f"GitHub API error {response.status_code} for {method} {url}: {safe_body}",
                    status_code=response.status_code,
                )

            return response

        raise RateLimitExceededError("GitHub rate limit retries exhausted.")

    async def rest_request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        """Execute a GitHub REST API request and return parsed JSON (or None on 204)."""
        response = await self._send_with_retry(
            method,
            path,
            params=params,
            json=json,
            headers=headers,
        )
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    async def graphql(
        self,
        query: str,
        *,
        variables: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute a GitHub GraphQL query or mutation and return the `data` payload."""
        body: dict[str, Any] = {"query": query}
        if variables:
            body["variables"] = variables

        response = await self._send_with_retry("POST", self.graphql_url, json=body)
        payload: dict[str, Any] = response.json()
        self._update_graphql_rate_limit(payload)

        if payload.get("errors"):
            raise GraphQLError(payload["errors"])

        data = payload.get("data")
        return data if isinstance(data, dict) else {}
