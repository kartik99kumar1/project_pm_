"""
Unit tests: embedding provider (mocked), security scanning.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.embeddings import chunk_text, get_embedding_provider
from app.services.security_scan import _run_custom_checks, run_security_scan


class TestChunking:
    def test_short_text(self):
        chunks = chunk_text("hello world", chunk_size=100)
        assert len(chunks) == 1

    def test_overlapping_chunks(self):
        text = "a" * 200
        chunks = chunk_text(text, chunk_size=100, chunk_overlap=20)
        assert len(chunks) >= 2
        # Verify overlap
        assert chunks[0][-20:] == chunks[1][:20]

    def test_exact_size(self):
        text = "a" * 100
        chunks = chunk_text(text, chunk_size=100)
        assert len(chunks) == 1


class TestEmbeddingProvider:
    def test_provider_factory(self):
        provider = get_embedding_provider()
        assert provider is not None


class TestCustomSecurityChecks:
    def test_detects_api_key(self, tmp_path: Path):
        (tmp_path / "config.py").write_text('API_KEY = "sk-abc123456789012345678901234567890123456789"')
        findings = _run_custom_checks(tmp_path)
        assert len(findings) > 0
        assert any("OpenAI API Key" in f.message for f in findings)

    def test_detects_aws_key(self, tmp_path: Path):
        (tmp_path / "creds.txt").write_text("AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE")
        findings = _run_custom_checks(tmp_path)
        assert len(findings) > 0
        assert any("AWS" in f.message for f in findings)

    def test_detects_private_key(self, tmp_path: Path):
        (tmp_path / "key.pem").write_text("-----BEGIN RSA PRIVATE KEY-----\ndata\n-----END RSA PRIVATE KEY-----")
        findings = _run_custom_checks(tmp_path)
        assert len(findings) > 0

    def test_clean_repo(self, tmp_path: Path):
        (tmp_path / "main.py").write_text("print('hello world')\nx = 42\n")
        findings = _run_custom_checks(tmp_path)
        assert len(findings) == 0


class TestSecurityScan:
    def test_scan_returns_result(self, tmp_path: Path):
        (tmp_path / "main.py").write_text("print('safe code')")
        result = run_security_scan(tmp_path)
        assert isinstance(result.findings, list)
        assert isinstance(result.passed, bool)
