"""Unit tests for the account identity layer (pure logic, no database)."""

import time

import pytest

from app import identity


def test_password_hash_roundtrip_and_tamper_resistance():
    stored = identity.hash_password("s3cret-passphrase")
    assert stored.startswith("pbkdf2_sha256$")
    assert identity.verify_password("s3cret-passphrase", stored)
    assert not identity.verify_password("wrong-password", stored)
    assert not identity.verify_password("s3cret-passphrase", stored.replace("600000", "599999"))
    with pytest.raises(ValueError):
        identity.hash_password("short")
    assert not identity.verify_password("x", "not-a-valid-hash")
    assert not identity.verify_password("x", "sha256$1$00$00")


def test_email_normalization_rejects_invalid_addresses():
    assert identity.normalize_email(" Basil@BIXO.local ") == "basil@bixo.local"
    for bad in ("", "no-at-sign", "a@b", "user@ domain.com", "user@domain"):
        with pytest.raises(ValueError):
            identity.normalize_email(bad)


def test_session_token_roundtrip_and_expiry():
    token = identity.issue_session_token(7, "unit-secret", ttl_seconds=600)
    assert identity.parse_session_token(token, "unit-secret") == 7
    assert identity.parse_session_token(token, "other-secret") is None
    assert identity.parse_session_token(token.replace("7:", "8:", 1), "unit-secret") is None

    past = int(time.time()) - 120
    expired = f"7:{past}:{identity._sign(b'unit-secret', f'bixo-account:7:{past}')}"
    assert identity.parse_session_token(expired, "unit-secret") is None
    assert identity.parse_session_token(None, "unit-secret") is None


def test_link_code_generation_is_unique_and_padded():
    codes = {identity.generate_link_code() for _ in range(50)}
    assert len(codes) == 50
    for code in codes:
        assert len(code) == 8
        assert code == code.upper()


def test_initial_role_resolution_is_server_side():
    assert identity.resolve_initial_role("basil@bixo.local", "basil@bixo.local") == "pending_owner"
    assert identity.resolve_initial_role("wife@example.com", "basil@bixo.local") == "diva"
    assert identity.resolve_initial_role("wife@example.com", "") == "diva"


def test_owner_promotion_requires_email_and_telegram_match():
    assert identity.can_become_owner("basil@bixo.local", "basil@bixo.local", 111, 111)
    assert not identity.can_become_owner("basil@bixo.local", "basil@bixo.local", 222, 111)
    assert not identity.can_become_owner("other@x.com", "basil@bixo.local", 111, 111)
    assert not identity.can_become_owner("basil@bixo.local", "", 111, 111)
    assert not identity.can_become_owner("basil@bixo.local", "basil@bixo.local", 111, 0)


def test_accounts_ddl_has_no_drop_or_delete():
    for ddl in (identity.ACCOUNTS_DDL, identity.LINK_CODES_DDL, identity.FETCH_REQUESTS_DDL):
        lowered = ddl.casefold()
        assert "create table if not exists" in lowered
        assert "drop" not in lowered
        assert "delete" not in lowered


def test_session_ttl_is_bounded():
    token = identity.issue_session_token(1, "s", ttl_seconds=10**9)
    expiry = int(token.split(":")[1])
    assert expiry - int(time.time()) <= 7 * 24 * 60 * 60
