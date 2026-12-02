import time
import uuid

import pytest

from relay.security.api_keys import generate_key, hash_key, key_matches, parse_prefix
from relay.security.passwords import hash_password, verify_password
from relay.security.sessions import SessionCodec


def test_generated_key_has_expected_shape() -> None:
    gen = generate_key()
    assert gen.plaintext.startswith(f"rk_{gen.prefix}_")
    assert parse_prefix(gen.plaintext) == gen.prefix
    assert gen.key_hash == hash_key(gen.plaintext)
    assert gen.plaintext not in gen.key_hash


def test_generated_keys_are_unique() -> None:
    keys = {generate_key().plaintext for _ in range(200)}
    assert len(keys) == 200


def test_parse_prefix_rejects_malformed_keys() -> None:
    assert parse_prefix("") is None
    assert parse_prefix("rk_short_abc") is None
    assert parse_prefix("sk_abcdefgh_" + "a" * 43) is None
    assert parse_prefix("rk_ABCDEFGH_" + "a" * 43) is None


def test_key_matches_only_the_exact_key() -> None:
    gen = generate_key()
    assert key_matches(gen.plaintext, gen.key_hash)
    assert not key_matches(gen.plaintext[:-1] + "x", gen.key_hash)


def test_password_hash_roundtrip() -> None:
    hashed = hash_password("s3cret-pass")
    assert hashed != "s3cret-pass"
    assert verify_password(hashed, "s3cret-pass")
    assert not verify_password(hashed, "wrong")
    assert not verify_password("not-a-hash", "s3cret-pass")


def test_session_codec_roundtrip_and_tamper() -> None:
    codec = SessionCodec("a-secret-key-for-tests", max_age_s=60)
    account_id = uuid.uuid4()
    token = codec.encode(account_id)
    assert codec.decode(token) == account_id
    assert codec.decode(token + "x") is None
    assert SessionCodec("another-secret-key-123", 60).decode(token) is None


def test_session_codec_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    codec = SessionCodec("a-secret-key-for-tests", max_age_s=10)
    issued_at = time.time() - 3600
    monkeypatch.setattr("itsdangerous.timed.time.time", lambda: issued_at)
    token = codec.encode(uuid.uuid4())
    monkeypatch.undo()
    assert codec.decode(token) is None
