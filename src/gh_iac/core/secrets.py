"""Secret masking and local libsodium SealedBox encryption utilities."""

from __future__ import annotations

import asyncio
from base64 import b64decode, b64encode
from collections.abc import Iterable

from nacl import encoding, public

MASKED_VALUE = "[SENSITIVE]"


class SecretString:
    """Wrapper for sensitive values that prevents accidental leakage in logs/reprs."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def get_secret_value(self) -> str:
        """Return the underlying raw secret string."""
        return self._value

    def __str__(self) -> str:
        return MASKED_VALUE

    def __repr__(self) -> str:
        return f"SecretString('{MASKED_VALUE}')"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, SecretString):
            return self._value == other._value
        return NotImplemented

    def __bool__(self) -> bool:
        return bool(self._value)


def mask_secrets(text: str, secrets: Iterable[str | SecretString]) -> str:
    """Replace any occurrence of known secret values in `text` with `[SENSITIVE]`."""
    masked = text
    for item in secrets:
        raw = item.get_secret_value() if isinstance(item, SecretString) else item
        if raw:
            masked = masked.replace(raw, MASKED_VALUE)
    return masked


def encrypt_secret_value(public_key_b64: str, plaintext: str) -> str:
    """Encrypt a plaintext secret using GitHub's base64-encoded libsodium public key."""
    pub_key = public.PublicKey(b64decode(public_key_b64), encoding.RawEncoder)
    sealed_box = public.SealedBox(pub_key)
    encrypted = sealed_box.encrypt(plaintext.encode("utf-8"))
    return b64encode(encrypted).decode("ascii")


async def encrypt_secret_value_async(public_key_b64: str, plaintext: str) -> str:
    """Offload CPU-bound libsodium encryption to a worker thread."""
    return await asyncio.to_thread(encrypt_secret_value, public_key_b64, plaintext)
