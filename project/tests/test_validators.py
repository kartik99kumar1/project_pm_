"""
Unit tests: validation pipeline nodes.
"""
from __future__ import annotations

import tempfile
from dataclasses import asdict
from pathlib import Path

import pytest

from app.pipeline.nodes import (
    domain_detection_node,
    env_file_validator_node,
    file_validator_node,
    repo_structure_validator_node,
)
from app.pipeline.state import ValidationState


def _make_state(workspace: Path, **kw) -> dict:
    s = ValidationState(
        solution_id="test-sol",
        job_id="test-job",
        workspace_path=str(workspace),
        submission_type="SNIPPET",
        **kw,
    )
    return asdict(s)


class TestFileValidatorNode:
    def test_valid_workspace(self, tmp_path: Path):
        (tmp_path / "main.py").write_text("print('hi')")
        result = file_validator_node(_make_state(tmp_path))
        assert result["file_validation_passed"] is True
        assert result["failed"] is False

    def test_empty_workspace(self, tmp_path: Path):
        result = file_validator_node(_make_state(tmp_path))
        assert result["failed"] is True
        assert "No files" in result["failure_reason"]

    def test_nonexistent_workspace(self):
        result = file_validator_node(_make_state(Path("/nonexistent/path")))
        assert result["failed"] is True


class TestEnvFileValidatorNode:
    def test_clean_env(self, tmp_path: Path):
        (tmp_path / ".env.example").write_text("API_KEY=changeme")
        (tmp_path / "main.py").write_text("x=1")
        state = file_validator_node(_make_state(tmp_path))
        result = env_file_validator_node(state)
        assert result["env_file_clean"] is True

    def test_secret_in_env(self, tmp_path: Path):
        (tmp_path / ".env").write_text("OPENAI_KEY=sk-abc123def456ghi789jkl012mno345pq")
        (tmp_path / "main.py").write_text("x=1")
        state = file_validator_node(_make_state(tmp_path))
        result = env_file_validator_node(state)
        assert result["env_file_clean"] is False


class TestRepoStructureValidator:
    def test_valid_structure(self, tmp_path: Path):
        (tmp_path / "README.md").write_text("# Hello")
        (tmp_path / "main.py").write_text("print('hi')")
        state = file_validator_node(_make_state(tmp_path))
        state = env_file_validator_node(state)
        result = repo_structure_validator_node(state)
        assert result["repo_structure_valid"] is True


class TestDomainDetectionNode:
    def test_python_detection(self, tmp_path: Path):
        (tmp_path / "app.py").write_text("from fastapi import FastAPI\napp = FastAPI()")
        (tmp_path / "requirements.txt").write_text("fastapi\nuvicorn\n")
        state = _make_state(tmp_path)
        state["failed"] = False
        result = domain_detection_node(state)
        assert result["graph_language"] == "python"
        assert result["graph_framework"] == "fastapi"
