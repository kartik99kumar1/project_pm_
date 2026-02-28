"""
Unit tests: ingestion agents.
"""
from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

import pytest

from app.services.ingestion import (
    FileHandlerAgent,
    GitHubCloneAgent,
    SnippetParserAgent,
    ZipExtractionAgent,
    _build_manifest,
    run_ingestion,
)


class TestZipExtraction:
    def test_valid_zip(self, tmp_path: Path):
        # Create a valid zip
        zip_path = tmp_path / "test.zip"
        with zipfile.ZipFile(str(zip_path), "w") as zf:
            zf.writestr("main.py", "print('hello')")
            zf.writestr("README.md", "# Test")

        extract_dir = tmp_path / "extracted"
        extract_dir.mkdir()
        result = ZipExtractionAgent.run("sol-1", zip_path, extract_dir)
        assert result.success
        assert len(result.manifest) == 2
        assert "python" in result.language_hints

    def test_invalid_zip(self, tmp_path: Path):
        bad_file = tmp_path / "notazip.zip"
        bad_file.write_text("not a zip")
        extract_dir = tmp_path / "extracted"
        extract_dir.mkdir()
        result = ZipExtractionAgent.run("sol-2", bad_file, extract_dir)
        assert not result.success
        assert "not a valid ZIP" in result.errors[0]

    def test_zip_slip_prevention(self, tmp_path: Path):
        zip_path = tmp_path / "evil.zip"
        with zipfile.ZipFile(str(zip_path), "w") as zf:
            zf.writestr("../../etc/passwd", "hacked")

        extract_dir = tmp_path / "extracted"
        extract_dir.mkdir()
        result = ZipExtractionAgent.run("sol-3", zip_path, extract_dir)
        assert not result.success
        assert any("Zip-slip" in e for e in result.errors)


class TestSnippetParser:
    def test_python_snippet(self, tmp_path: Path):
        (tmp_path / "main.py").write_text("import requests\nprint('hello')")
        result = SnippetParserAgent.run("sol-4", tmp_path, "main.py")
        assert result.success
        assert (tmp_path / "README.md").exists()
        assert (tmp_path / "requirements.txt").exists()

    def test_missing_file(self, tmp_path: Path):
        result = SnippetParserAgent.run("sol-5", tmp_path, "nonexistent.py")
        assert not result.success


class TestFileHandler:
    def test_with_files(self, tmp_path: Path):
        (tmp_path / "app.js").write_text("console.log('hi')")
        result = FileHandlerAgent.run("sol-6", tmp_path)
        assert result.success
        assert (tmp_path / "README.md").exists()

    def test_empty_workspace(self, tmp_path: Path):
        result = FileHandlerAgent.run("sol-7", tmp_path)
        assert not result.success


class TestGitHubCloneAgent:
    def test_disallowed_host(self):
        result = GitHubCloneAgent.run("sol-8", "https://evil.com/repo.git", Path("/tmp/dummy"))
        assert not result.success
        assert "not in allowlist" in result.errors[0]

    def test_non_http_scheme(self):
        result = GitHubCloneAgent.run("sol-9", "ftp://github.com/repo.git", Path("/tmp/dummy"))
        assert not result.success
        assert "HTTP(S)" in result.errors[0]


class TestBuildManifest:
    def test_manifest_with_files(self, tmp_path: Path):
        (tmp_path / "hello.py").write_text("print('hello')")
        (tmp_path / "data.json").write_text('{"key": "val"}')
        manifest, hints = _build_manifest(tmp_path)
        assert len(manifest) == 2
        assert all(entry.sha256 for entry in manifest)
        assert "python" in hints
