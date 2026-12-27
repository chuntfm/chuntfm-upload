"""Approval secret and signatures of the admin page, as in the canonical text v1."""

import hashlib
import hmac
import re

ADMIN_KEY = re.compile(r"[A-Za-z0-9_-]{22,64}")
ROUNDS = 600_000
MIN_PASSWORD = 16


def approval_secret(password: str, admin_key: str) -> bytes:
    salt = hashlib.sha256(f"chunt-admin-salt:{admin_key}".encode()).digest()
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ROUNDS)
    return hmac.digest(key, b"approve", "sha256")


def canonical(
    number: int, kind: str, name: str, mixcloud_key: str | None, places: list[str] | None, length: int | None, decision: str, time: int,
) -> str:
    return "\n".join([
        "v1", str(number), kind, name, mixcloud_key or "", ",".join(sorted(places or [])),
        "" if length is None else str(length), decision, str(time),
    ])


def signature(secret: bytes, text: str) -> str:
    return hmac.new(secret, text.encode("utf-8"), hashlib.sha256).hexdigest()


def is_valid(secret: bytes, text: str, given: str) -> bool:
    return hmac.compare_digest(signature(secret, text), given)
