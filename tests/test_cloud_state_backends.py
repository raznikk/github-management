"""Unit tests for Phase 3.3.2: Cloud Object Storage StateBackends + AES-256-GCM encryption."""

from __future__ import annotations

import pytest

from gh_iac.core.state import (
    ResourceState,
    StateBackend,
    StateFile,
    StateLockError,
    compute_config_hash,
)
from gh_iac.core.state_cloud import (
    AzureBlobStateBackend,
    GCSStateBackend,
    S3StateBackend,
    decrypt_state_bytes,
    encrypt_state_bytes,
)


class _InMemoryObjectStore:
    """In-memory `ObjectStoreAdapter` for deterministic cloud backend testing."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def get_object(self, key: str) -> bytes | None:
        return self.objects.get(key)

    def put_object(self, key: str, data: bytes, *, if_not_exists: bool = False) -> None:
        if if_not_exists and key in self.objects:
            raise StateLockError(f"Lock '{key}' already held.")
        self.objects[key] = data

    def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)


def test_aes_256_gcm_state_encryption_roundtrip() -> None:
    plaintext = b'{"version":1,"project":"acme","resources":{}}'
    encrypted = encrypt_state_bytes(plaintext, "my-strong-passphrase")
    assert b"acme" not in encrypted
    assert b"AES-256-GCM" in encrypted
    assert decrypt_state_bytes(encrypted, "my-strong-passphrase") == plaintext


@pytest.mark.asyncio
async def test_s3_gcs_azure_backends_with_encryption_and_locking() -> None:
    for backend in (
        S3StateBackend(
            bucket="acme-state",
            key="prod/state.json",
            encryption_passphrase="secret-passphrase",
            adapter=_InMemoryObjectStore(),
        ),
        GCSStateBackend(
            bucket="acme-state",
            key="prod/state.json",
            encryption_passphrase="secret-passphrase",
            adapter=_InMemoryObjectStore(),
        ),
        AzureBlobStateBackend(
            container="acme-state",
            key="prod/state.json",
            encryption_passphrase="secret-passphrase",
            adapter=_InMemoryObjectStore(),
        ),
    ):
        assert isinstance(backend, StateBackend)
        assert (await backend.read()).resources == {}

        async with backend.locked(holder="ci-runner"):
            with pytest.raises(StateLockError):
                await backend.lock(holder="other-runner")

            state = StateFile(
                project="acme-cloud",
                resources={
                    "repository.billing": ResourceState(
                        resource_id="repository.billing",
                        kind="repository",
                        remote_id="acme/svc-billing",
                        node_id="R_1",
                        config_hash=compute_config_hash({"name": "svc-billing"}),
                        attributes={"name": "svc-billing"},
                    )
                },
            )
            await backend.write(state)

        loaded = await backend.read()
        assert loaded.project == "acme-cloud"
        assert "repository.billing" in loaded.resources
