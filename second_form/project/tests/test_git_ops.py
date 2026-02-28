"""
Unit tests: Git operations (mocked).
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.services.git_ops import GitPushResult, push_solution_to_central_repo


class TestGitOps:
    @patch("app.services.git_ops._ensure_repo_cloned")
    @patch("app.services.git_ops._run_git")
    def test_push_success(self, mock_git, mock_clone, tmp_path: Path):
        mock_clone.return_value = str(tmp_path)
        mock_git.return_value = MagicMock(returncode=0, stdout="abc123\n", stderr="")

        workspace = tmp_path / "workspace"
        workspace.mkdir()
        (workspace / "main.py").write_text("print('hi')")

        result = push_solution_to_central_repo(
            solution_id="test-sol-id",
            workspace_path=str(workspace),
            metadata={"title": "test"},
            validation_report={"passed": True},
        )

        assert result.success is True
        assert (tmp_path / "test-sol-id" / "metadata.json").exists()

    @patch("app.services.git_ops._ensure_repo_cloned")
    def test_clone_failure(self, mock_clone):
        mock_clone.side_effect = RuntimeError("Clone failed")
        result = push_solution_to_central_repo(
            solution_id="fail-sol",
            workspace_path="/nonexistent",
            metadata={},
            validation_report={},
        )
        assert result.success is False
        assert "Clone/pull failed" in result.error
