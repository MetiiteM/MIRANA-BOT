import asyncio
from datetime import datetime
from functools import cache
from secrets import token_urlsafe

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from pydantic import SecretStr

_PASSWORDS = PasswordHasher()


@cache
def _dummy_hash() -> str:
    return _PASSWORDS.hash(token_urlsafe(32))


def _check_password(value: str, digest: str | None) -> bool:
    try:
        result = _PASSWORDS.verify(digest if digest is not None else _dummy_hash(), value)
    except (VerificationError, InvalidHashError):
        return False
    return bool(result and digest is not None)


async def hash_password(password: SecretStr) -> str:
    return await asyncio.to_thread(_PASSWORDS.hash, password.get_secret_value())


async def verify_password(password: SecretStr, digest: str | None) -> bool:
    return await asyncio.to_thread(_check_password, password.get_secret_value(), digest)


def totp_counter(seed: str, code: str, now: datetime) -> int | None:
    if len(code) != 6 or not code.isascii() or not code.isdecimal():
        return None
    totp = pyotp.TOTP(seed)
    try:
        if totp.verify(code, for_time=now, valid_window=0):
            return int(now.timestamp()) // totp.interval
    except (ValueError, TypeError):
        return None
    return None
