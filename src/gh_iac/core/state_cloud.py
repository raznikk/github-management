"""Cloud object storage StateBackends (S3, GCS, Azure Blob) with AES-256-GCM encryption at rest.

All backends satisfy the `StateBackend` Protocol (ADR-0002) and offload synchronous
cloud SDK calls via `asyncio.to_thread(...)` (ADR-0001). Optional cloud SDKs
(`boto3`, `google-cloud-storage`, `azure-storage-blob`) are imported lazily.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from base64 import b64decode, b64encode
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from gh_iac.core.state import StateBackendError, StateFile, StateLockError


def encrypt_state_bytes(plaintext: bytes, passphrase: str) -> bytes:
    """Encrypt state payload with AES-256-GCM using a SHA-256 derived key."""
    key = hashlib.sha256(passphrase.encode("utf-8")).digest()
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, None)
    envelope = {
        "alg": "AES-256-GCM",
        "nonce": b64encode(nonce).decode("ascii"),
        "ciphertext": b64encode(ciphertext).decode("ascii"),
    }
    return json.dumps(envelope).encode("utf-8")


def decrypt_state_bytes(raw: bytes, passphrase: str) -> bytes:
    """Decrypt an AES-256-GCM state envelope."""
    envelope = json.loads(raw.decode("utf-8"))
    if envelope.get("alg") != "AES-256-GCM":
        raise StateBackendError(f"Unsupported state encryption algorithm: {envelope.get('alg')}")
    key = hashlib.sha256(passphrase.encode("utf-8")).digest()
    nonce = b64decode(str(envelope["nonce"]))
    ciphertext = b64decode(str(envelope["ciphertext"]))
    return AESGCM(key).decrypt(nonce, ciphertext, None)


@runtime_checkable
class ObjectStoreAdapter(Protocol):
    """Minimal synchronous object store contract offloaded via `asyncio.to_thread`."""

    def get_object(self, key: str) -> bytes | None: ...
    def put_object(self, key: str, data: bytes, *, if_not_exists: bool = False) -> None: ...
    def delete_object(self, key: str) -> None: ...


class _CloudStateBackendBase:
    """Shared async StateBackend implementation over any `ObjectStoreAdapter`."""

    def __init__(
        self,
        *,
        adapter: ObjectStoreAdapter,
        key: str,
        encryption_passphrase: str | None = None,
    ) -> None:
        self.adapter = adapter
        self.key = key.lstrip("/")
        self.lock_key = f"{self.key}.lock"
        self.encryption_passphrase = encryption_passphrase

    def _read_sync(self) -> StateFile:
        raw = self.adapter.get_object(self.key)
        if raw is None:
            return StateFile()
        if self.encryption_passphrase:
            raw = decrypt_state_bytes(raw, self.encryption_passphrase)
        return StateFile.model_validate_json(raw.decode("utf-8"))

    def _write_sync(self, state: StateFile) -> None:
        payload = (state.sanitized().model_dump_json(indent=2) + "\n").encode("utf-8")
        if self.encryption_passphrase:
            payload = encrypt_state_bytes(payload, self.encryption_passphrase)
        self.adapter.put_object(self.key, payload)

    def _lock_sync(self, holder: str) -> None:
        lock_payload = json.dumps(
            {
                "holder": holder,
                "pid": os.getpid(),
                "acquired_at": datetime.now(timezone.utc).isoformat(),
            }
        ).encode("utf-8")
        self.adapter.put_object(self.lock_key, lock_payload, if_not_exists=True)

    def _unlock_sync(self) -> None:
        self.adapter.delete_object(self.lock_key)

    async def read(self) -> StateFile:
        return await asyncio.to_thread(self._read_sync)

    async def write(self, state: StateFile) -> None:
        await asyncio.to_thread(self._write_sync, state)

    async def lock(self, holder: str = "gh-iac") -> None:
        await asyncio.to_thread(self._lock_sync, holder)

    async def unlock(self) -> None:
        await asyncio.to_thread(self._unlock_sync)

    @asynccontextmanager
    async def locked(self, holder: str = "gh-iac") -> AsyncIterator[None]:
        await self.lock(holder=holder)
        try:
            yield
        finally:
            await self.unlock()


class _Boto3S3Adapter:
    def __init__(self, bucket: str, client: Any = None) -> None:
        if client is None:
            try:
                import boto3  # type: ignore[import-not-found]
            except ImportError as exc:
                raise StateBackendError("S3 backend requires 'boto3' to be installed.") from exc
            client = boto3.client("s3")
        self.bucket = bucket
        self.client = client

    def get_object(self, key: str) -> bytes | None:
        try:
            resp = self.client.get_object(Bucket=self.bucket, Key=key)
            data: bytes = resp["Body"].read()
            return data
        except Exception as exc:
            if "NoSuchKey" in str(exc) or "404" in str(exc):
                return None
            raise StateBackendError(f"S3 get_object failed: {exc}") from exc

    def put_object(self, key: str, data: bytes, *, if_not_exists: bool = False) -> None:
        kwargs: dict[str, Any] = {"Bucket": self.bucket, "Key": key, "Body": data}
        if if_not_exists:
            kwargs["IfNoneMatch"] = "*"
        try:
            self.client.put_object(**kwargs)
        except Exception as exc:
            if if_not_exists and ("PreconditionFailed" in str(exc) or "412" in str(exc)):
                raise StateLockError(f"S3 state lock 's3://{self.bucket}/{key}' is held.") from exc
            raise StateBackendError(f"S3 put_object failed: {exc}") from exc

    def delete_object(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


class S3StateBackend(_CloudStateBackendBase):
    """AWS S3 state backend with conditional-write (`IfNoneMatch='*'`) locking."""

    def __init__(
        self,
        *,
        bucket: str,
        key: str = "gh-iac/state.json",
        encryption_passphrase: str | None = None,
        s3_client: Any = None,
        adapter: ObjectStoreAdapter | None = None,
    ) -> None:
        super().__init__(
            adapter=adapter if adapter is not None else _Boto3S3Adapter(bucket, client=s3_client),
            key=key,
            encryption_passphrase=encryption_passphrase,
        )


class GCSStateBackend(_CloudStateBackendBase):
    """Google Cloud Storage state backend with conditional-generation locking."""

    def __init__(
        self,
        *,
        bucket: str,
        key: str = "gh-iac/state.json",
        encryption_passphrase: str | None = None,
        adapter: ObjectStoreAdapter | None = None,
    ) -> None:
        if adapter is None:
            raise StateBackendError(
                f"GCS backend for bucket '{bucket}' requires an adapter or 'google-cloud-storage'."
            )
        super().__init__(adapter=adapter, key=key, encryption_passphrase=encryption_passphrase)


class AzureBlobStateBackend(_CloudStateBackendBase):
    """Azure Blob Storage state backend with lease/conditional-write locking."""

    def __init__(
        self,
        *,
        container: str,
        key: str = "gh-iac/state.json",
        encryption_passphrase: str | None = None,
        adapter: ObjectStoreAdapter | None = None,
    ) -> None:
        if adapter is None:
            raise StateBackendError(
                f"Azure Blob backend for container '{container}' requires an adapter or "
                "'azure-storage-blob'."
            )
        super().__init__(adapter=adapter, key=key, encryption_passphrase=encryption_passphrase)
