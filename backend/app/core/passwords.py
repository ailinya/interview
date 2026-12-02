from hashlib import pbkdf2_hmac
from hmac import compare_digest
from re import fullmatch

from pwdlib import PasswordHash
from pwdlib.exceptions import HashVerificationError, UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher


_password_hash = PasswordHash((Argon2Hasher(),))
_dummy_hash = _password_hash.hash("dummy-account-verification")


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, stored: str | None) -> tuple[bool, str | None]:
    # Previous P0 deployments used PBKDF2-SHA256 with this exact format and cost.
    legacy = fullmatch(
        r"pbkdf2_sha256\$600000\$([0-9a-f]{32})\$([0-9a-f]{64})", stored or ""
    )
    if legacy:
        salt, expected = legacy.groups()
        actual = pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000)
        if compare_digest(actual.hex(), expected):
            return True, hash_password(password)
        return False, None

    if stored is not None:
        try:
            return _password_hash.verify_and_update(password, stored)
        except (HashVerificationError, UnknownHashError):
            pass
    _password_hash.verify(password, _dummy_hash)
    return False, None
