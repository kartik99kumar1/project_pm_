"""
Unit tests: sandbox execution (mocked Docker).
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.services.sandbox import ExecutionResult, _detect_runtime, _get_commands, run_in_sandbox


class TestRuntimeDetection:
    def test_python_by_requirements(self, tmp_path: Path):
        (tmp_path / "requirements.txt").write_text("fastapi\n")
        assert _detect_runtime(tmp_path) == "python"

    def test_javascript_by_packagejson(self, tmp_path: Path):
        (tmp_path / "package.json").write_text("{}")
        assert _detect_runtime(tmp_path) == "javascript"

    def test_java_by_pom(self, tmp_path: Path):
        (tmp_path / "pom.xml").write_text("<project/>")
        assert _detect_runtime(tmp_path) == "java"

    def test_go_by_gomod(self, tmp_path: Path):
        (tmp_path / "go.mod").write_text("module example")
        assert _detect_runtime(tmp_path) == "go"

    def test_fallback_python(self, tmp_path: Path):
        (tmp_path / "main.py").write_text("x=1")
        assert _detect_runtime(tmp_path) == "python"


class TestSandboxExecution:
    @patch("app.services.sandbox.settings")
    def test_sandbox_disabled(self, mock_settings, tmp_path: Path):
        mock_settings.DOCKER_ENABLED = False
        result = run_in_sandbox(tmp_path)
        assert result.success is True
        assert "skipped" in result.run_logs

    @patch("subprocess.run")
    @patch("app.services.sandbox.settings")
    def test_sandbox_success(self, mock_settings, mock_run, tmp_path: Path):
        mock_settings.DOCKER_ENABLED = True
        mock_settings.DOCKER_TIMEOUT_SECONDS = 60
        mock_settings.DOCKER_CPU_LIMIT = 1.0
        mock_settings.DOCKER_MEMORY_LIMIT_MB = 512
        mock_settings.DOCKER_DISABLE_NETWORK = True
        mock_settings.DOCKER_READ_ONLY_FS = True
        mock_settings.DOCKER_RUN_AS_NON_ROOT = True

        # Main run succeeds
        mock_run.side_effect = [
            MagicMock(returncode=0, stdout="All tests passed", stderr=""),
            MagicMock(returncode=0),  # cleanup
        ]
        (tmp_path / "main.py").write_text("print('hi')")
        result = run_in_sandbox(tmp_path, "python")
        assert result.success is True
        assert result.exit_code == 0

    @patch("subprocess.run")
    @patch("app.services.sandbox.settings")
    def test_sandbox_timeout(self, mock_settings, mock_run, tmp_path: Path):
        mock_settings.DOCKER_ENABLED = True
        mock_settings.DOCKER_TIMEOUT_SECONDS = 5
        mock_settings.DOCKER_CPU_LIMIT = 1.0
        mock_settings.DOCKER_MEMORY_LIMIT_MB = 512
        mock_settings.DOCKER_DISABLE_NETWORK = True
        mock_settings.DOCKER_READ_ONLY_FS = True
        mock_settings.DOCKER_RUN_AS_NON_ROOT = True

        mock_run.side_effect = [
            subprocess.TimeoutExpired(cmd="docker run", timeout=5),
            MagicMock(returncode=0),  # kill
            MagicMock(returncode=0),  # rm
        ]
        result = run_in_sandbox(tmp_path, "python")
        assert result.success is False
        assert "timed out" in result.error
