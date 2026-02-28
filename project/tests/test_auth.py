"""
Unit tests: auth & security utilities.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)


class TestPasswordHashing:
    def test_hash_and_verify(self):
        plain = "MySecureP@ssw0rd!"
        hashed = hash_password(plain)
        assert hashed != plain
        assert verify_password(plain, hashed)

    def test_wrong_password_fails(self):
        hashed = hash_password("correct")
        assert not verify_password("wrong", hashed)


class TestTokenCreation:
    def test_access_token_decodes(self):
        uid = str(uuid.uuid4())
        token = create_access_token(uid, "USER")
        payload = decode_token(token)
        assert payload["sub"] == uid
        assert payload["role"] == "USER"
        assert "exp" in payload

    def test_refresh_token_has_type(self):
        uid = str(uuid.uuid4())
        raw, expires = create_refresh_token(uid)
        payload = decode_token(raw)
        assert payload["type"] == "refresh"
        assert payload["sub"] == uid
        assert expires > datetime.now(timezone.utc)

    def test_expired_token_raises(self):
        import app.core.config as cfg
        original = cfg.settings.ACCESS_TOKEN_EXPIRE_MINUTES
        cfg.settings.ACCESS_TOKEN_EXPIRE_MINUTES = -1  # expired
        token = create_access_token(str(uuid.uuid4()), "USER")
        cfg.settings.ACCESS_TOKEN_EXPIRE_MINUTES = original
        with pytest.raises(jwt.ExpiredSignatureError):
            decode_token(token)

    def test_hash_token(self):
        token = "some-refresh-token"
        h1 = hash_token(token)
        h2 = hash_token(token)
        assert h1 == h2
        assert len(h1) == 64  # SHA-256 hex


class TestRBAC:
    def test_role_enum_values(self):
        from app.core.enums import UserRole
        assert UserRole.USER.value == "USER"
        assert UserRole.EXPERT.value == "EXPERT"
        assert UserRole.ADMIN.value == "ADMIN"
