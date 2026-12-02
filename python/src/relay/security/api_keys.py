"""API key format, generation and hashing.

A key looks like ``rk_<prefix>_<secret>``. The prefix is public and shown in the dashboard.
The secret is 32 random bytes, so a plain SHA-256 of the whole key is safe to store:
there is nothing to brute-force.
"""

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

KEY_SCHEME = "rk"
PREFIX_LEN = 8
_PREFIX_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
_KEY_RE = re.compile(rf"^{KEY_SCHEME}_([a-z0-9]{{{PREFIX_LEN}}})_([A-Za-z0-9_-]{{43}})$")


@dataclass(frozen=True, slots=True)
class GeneratedKey:
    plaintext: str
    prefix: str
    key_hash: str


def hash_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode()).hexdigest()


def generate_key() -> GeneratedKey:
    prefix = "".join(secrets.choice(_PREFIX_ALPHABET) for _ in range(PREFIX_LEN))
    plaintext = f"{KEY_SCHEME}_{prefix}_{secrets.token_urlsafe(32)}"
    return GeneratedKey(plaintext=plaintext, prefix=prefix, key_hash=hash_key(plaintext))


def parse_prefix(plaintext: str) -> str | None:
    """Return the prefix of a well-formed key, or None."""
    match = _KEY_RE.match(plaintext)
    return match.group(1) if match else None


def key_matches(plaintext: str, key_hash: str) -> bool:
    return hmac.compare_digest(hash_key(plaintext), key_hash)
