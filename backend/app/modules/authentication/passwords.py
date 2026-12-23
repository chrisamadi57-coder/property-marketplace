"""Argon2id hashing, run off the event loop because it is deliberately slow."""

import asyncio

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

_hasher = PasswordHasher()  # Argon2id with the library's RFC 9106 low-memory profile
# Verified when an account does not exist, so response time does not reveal it.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_hasher.hash, password)


async def verify_password(stored_hash: str | None, password: str) -> bool:
    try:
        await asyncio.to_thread(_hasher.verify, stored_hash or _DUMMY_HASH, password)
    except VerificationError:
        return False
    return stored_hash is not None


def needs_rehash(stored_hash: str) -> bool:
    return _hasher.check_needs_rehash(stored_hash)
