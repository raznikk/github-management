"""Unit tests for secrets, auth adapters, and the hybrid async GitHub client."""

from __future__ import annotations

from base64 import b64decode, b64encode
from datetime import datetime, timedelta, timezone

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from nacl import public

from gh_iac.core.auth import (
    AuthError,
    GitHubAppAuthProvider,
    PATAuthProvider,
    build_auth_provider,
)
from gh_iac.core.client import (
    GitHubAPIError,
    GitHubClient,
    GraphQLError,
    RateLimitExceededError,
    resolve_graphql_url,
)
from gh_iac.core.config import AuthConfig, TargetConfig
from gh_iac.core.secrets import (
    MASKED_VALUE,
    SecretString,
    encrypt_secret_value_async,
    mask_secrets,
)


def _generate_rsa_pem() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    pub_pem = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return priv_pem, pub_pem


def test_secret_string_masks_repr_and_str() -> None:
    secret = SecretString("ghp_super_secret_token")
    assert str(secret) == MASKED_VALUE
    assert repr(secret) == f"SecretString('{MASKED_VALUE}')"
    assert "ghp_super_secret_token" not in str(secret)
    assert secret.get_secret_value() == "ghp_super_secret_token"
    assert mask_secrets("header ghp_super_secret_token failed", [secret]) == (
        f"header {MASKED_VALUE} failed"
    )


@pytest.mark.asyncio
async def test_libsodium_sealed_box_encryption_roundtrip() -> None:
    priv = public.PrivateKey.generate()
    pub_b64 = b64encode(bytes(priv.public_key)).decode("ascii")

    encrypted_b64 = await encrypt_secret_value_async(pub_b64, "my-actions-secret")
    decrypted = public.SealedBox(priv).decrypt(b64decode(encrypted_b64)).decode("utf-8")
    assert decrypted == "my-actions-secret"


@pytest.mark.asyncio
async def test_pat_auth_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_GH_TOKEN", "ghp_test_123")
    provider = PATAuthProvider(token_env="env:MY_GH_TOKEN")
    async with httpx.AsyncClient() as http:
        token = await provider.get_token(http)
    assert token.get_secret_value() == "ghp_test_123"


@pytest.mark.asyncio
async def test_pat_auth_missing_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MISSING_TOKEN", raising=False)
    provider = PATAuthProvider(token_env="MISSING_TOKEN")
    async with httpx.AsyncClient() as http:
        with pytest.raises(AuthError, match="MISSING_TOKEN"):
            await provider.get_token(http)


@pytest.mark.asyncio
@respx.mock
async def test_github_app_auth_jwt_and_token_caching(monkeypatch: pytest.MonkeyPatch) -> None:
    priv_pem, pub_pem = _generate_rsa_pem()
    monkeypatch.setenv("GH_APP_PRIVATE_KEY", priv_pem)

    expires = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    route = respx.post("https://api.github.com/app/installations/999/access_tokens").mock(
        return_value=httpx.Response(
            201,
            json={"token": "ghs_install_token_abc", "expires_at": expires},
        )
    )

    cfg = AuthConfig(
        method="github_app",
        app_id=42,
        installation_id=999,
        private_key_env="GH_APP_PRIVATE_KEY",
    )
    provider = build_auth_provider(cfg, api_url="https://api.github.com")
    assert isinstance(provider, GitHubAppAuthProvider)

    # Verify JWT signature with matching public key
    signed = provider.create_jwt()
    decoded = jwt.decode(signed, pub_pem, algorithms=["RS256"])
    assert decoded["iss"] == "42"

    async with httpx.AsyncClient() as http:
        t1 = await provider.get_token(http)
        t2 = await provider.get_token(http)

    assert t1.get_secret_value() == "ghs_install_token_abc"
    assert t2 == t1
    assert route.call_count == 1  # cached on second call


def test_resolve_graphql_url_ghec_and_ghes() -> None:
    assert resolve_graphql_url("https://api.github.com") == "https://api.github.com/graphql"
    assert (
        resolve_graphql_url("https://github.corp.internal/api/v3")
        == "https://github.corp.internal/api/graphql"
    )


@pytest.mark.asyncio
@respx.mock
async def test_client_rest_and_graphql_with_rate_limit_tracking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_live_tok")

    respx.get("https://api.github.com/orgs/acme").mock(
        return_value=httpx.Response(
            200,
            json={"login": "acme", "id": 1},
            headers={
                "X-RateLimit-Limit": "5000",
                "X-RateLimit-Remaining": "4999",
                "X-RateLimit-Reset": "1800000000",
            },
        )
    )
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(
            200,
            json={
                "data": {
                    "viewer": {"login": "octocat"},
                    "rateLimit": {"limit": 5000, "remaining": 4990, "cost": 2},
                }
            },
        )
    )

    async with GitHubClient(
        target=TargetConfig(),
        auth=PATAuthProvider(),
    ) as client:
        org = await client.rest_request("GET", "/orgs/acme")
        assert org["login"] == "acme"
        assert client.rate_limit.remaining == 4999

        data = await client.graphql("{ viewer { login } rateLimit { limit remaining cost } }")
        assert data["viewer"]["login"] == "octocat"
        assert client.rate_limit.remaining == 4990
        assert client.rate_limit.last_cost == 2


@pytest.mark.asyncio
@respx.mock
async def test_client_retries_on_429_and_403_secondary_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_retry_tok")

    route = respx.get("https://api.github.com/repos/acme/app").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(
                403,
                json={"message": "You have exceeded a secondary rate limit."},
                headers={"Retry-After": "0"},
            ),
            httpx.Response(200, json={"name": "app"}),
        ]
    )

    async with GitHubClient(
        target=TargetConfig(),
        auth=PATAuthProvider(),
        max_retries=3,
        base_backoff=0.001,
    ) as client:
        repo = await client.rest_request("GET", "/repos/acme/app")

    assert repo["name"] == "app"
    assert route.call_count == 3


@pytest.mark.asyncio
@respx.mock
async def test_client_raises_after_rate_limit_retries_exhausted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_exhaust_tok")
    respx.get("https://api.github.com/repos/acme/app").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "0"})
    )

    async with GitHubClient(
        target=TargetConfig(),
        auth=PATAuthProvider(),
        max_retries=1,
        base_backoff=0.001,
    ) as client:
        with pytest.raises(RateLimitExceededError):
            await client.rest_request("GET", "/repos/acme/app")


@pytest.mark.asyncio
@respx.mock
async def test_client_masks_token_in_error_and_raises_graphql_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret_leak_check")
    respx.get("https://api.github.com/fail").mock(
        return_value=httpx.Response(401, text="Bad token ghp_secret_leak_check")
    )
    respx.post("https://api.github.com/graphql").mock(
        return_value=httpx.Response(200, json={"errors": [{"message": "Could not resolve"}]})
    )

    async with GitHubClient(target=TargetConfig(), auth=PATAuthProvider()) as client:
        with pytest.raises(GitHubAPIError) as api_exc:
            await client.rest_request("GET", "/fail")
        assert "ghp_secret_leak_check" not in str(api_exc.value)
        assert MASKED_VALUE in str(api_exc.value)

        with pytest.raises(GraphQLError, match="Could not resolve"):
            await client.graphql("{ bad }")
