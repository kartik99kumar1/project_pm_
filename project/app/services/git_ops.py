"""
Central Git repository integration.

On expert ACCEPT:
1. Clone/pull central repo
2. Create folder for solution_id
3. Write metadata.json + validation_report.json
4. Copy code
5. Commit with message including solution_id
6. Push (handle conflicts via rebase/pull strategy)
7. On failure: mark PUSH_FAILED, allow admin retry
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class GitPushResult:
    success: bool = False
    central_repo_path: str = ""
    central_repo_url: str = ""
    commit_sha: str = ""
    error: str = ""


def _run_git(args: list[str], cwd: str, timeout: int = 60) -> subprocess.CompletedProcess:
    """Run a git command with GIT_SSH_COMMAND for key-based auth."""
    env = os.environ.copy()
    if settings.GIT_SSH_KEY_PATH:
        env["GIT_SSH_COMMAND"] = f"ssh -i {settings.GIT_SSH_KEY_PATH} -o StrictHostKeyChecking=no"
    env["GIT_AUTHOR_NAME"] = settings.GIT_COMMIT_AUTHOR_NAME
    env["GIT_AUTHOR_EMAIL"] = settings.GIT_COMMIT_AUTHOR_EMAIL
    env["GIT_COMMITTER_NAME"] = settings.GIT_COMMIT_AUTHOR_NAME
    env["GIT_COMMITTER_EMAIL"] = settings.GIT_COMMIT_AUTHOR_EMAIL

    return subprocess.run(
        ["git"] + args,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )


def _ensure_repo_cloned() -> str:
    """Ensure the central repo is cloned locally. Returns local path."""
    local = settings.CENTRAL_REPO_LOCAL_PATH
    if Path(local, ".git").exists():
        # Pull latest
        result = _run_git(["pull", "--rebase", "origin", settings.CENTRAL_REPO_BRANCH], cwd=local)
        if result.returncode != 0:
            logger.warning("git pull failed, attempting fresh clone: %s", result.stderr[:300])
            shutil.rmtree(local, ignore_errors=True)
        else:
            return local

    Path(local).parent.mkdir(parents=True, exist_ok=True)
    result = _run_git(
        ["clone", "--branch", settings.CENTRAL_REPO_BRANCH, "--depth", "1", settings.CENTRAL_REPO_GIT_URL, local],
        cwd=str(Path(local).parent),
        timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Failed to clone central repo: {result.stderr[:500]}")
    return local


def push_solution_to_central_repo(
    solution_id: str,
    workspace_path: str,
    metadata: dict,
    validation_report: dict,
) -> GitPushResult:
    """
    Push an approved solution to the central repository.
    Implements idempotency: if folder already exists, overwrites.
    """
    result = GitPushResult()

    try:
        repo_path = _ensure_repo_cloned()
    except Exception as e:
        result.error = f"Clone/pull failed: {str(e)[:500]}"
        logger.error(result.error)
        return result

    # Create solution folder
    sol_dir = Path(repo_path) / solution_id
    sol_dir.mkdir(parents=True, exist_ok=True)

    # Write metadata
    (sol_dir / "metadata.json").write_text(json.dumps(metadata, indent=2, default=str))
    (sol_dir / "validation_report.json").write_text(json.dumps(validation_report, indent=2, default=str))

    # Copy code (skip hidden git dirs)
    src = Path(workspace_path)
    if src.exists():
        for item in src.iterdir():
            if item.name.startswith(".git"):
                continue
            dest = sol_dir / item.name
            if item.is_dir():
                shutil.copytree(str(item), str(dest), dirs_exist_ok=True)
            else:
                shutil.copy2(str(item), str(dest))

    # Git add + commit
    _run_git(["add", "-A"], cwd=repo_path)
    commit_msg = f"Add solution {solution_id}\n\nAuto-committed by Solution Repository Platform"
    commit_result = _run_git(["commit", "-m", commit_msg, "--allow-empty"], cwd=repo_path)
    if commit_result.returncode != 0:
        logger.warning("Commit issue: %s", commit_result.stderr[:300])

    # Get commit SHA
    sha_result = _run_git(["rev-parse", "HEAD"], cwd=repo_path)
    result.commit_sha = sha_result.stdout.strip() if sha_result.returncode == 0 else ""

    # Push with retry (rebase on conflict)
    max_retries = 3
    for attempt in range(max_retries):
        push_result = _run_git(["push", "origin", settings.CENTRAL_REPO_BRANCH], cwd=repo_path, timeout=120)
        if push_result.returncode == 0:
            result.success = True
            result.central_repo_path = str(sol_dir.relative_to(repo_path))
            # Construct URL
            git_url = settings.CENTRAL_REPO_GIT_URL
            if git_url.endswith(".git"):
                git_url = git_url[:-4]
            if "github.com" in git_url:
                result.central_repo_url = f"{git_url.replace('git@github.com:', 'https://github.com/')}/tree/{settings.CENTRAL_REPO_BRANCH}/{solution_id}"
            else:
                result.central_repo_url = f"{git_url}/tree/{settings.CENTRAL_REPO_BRANCH}/{solution_id}"
            logger.info("Pushed solution %s to central repo", solution_id)
            return result

        logger.warning("Push failed (attempt %d/%d): %s", attempt + 1, max_retries, push_result.stderr[:300])
        # Try rebase
        _run_git(["pull", "--rebase", "origin", settings.CENTRAL_REPO_BRANCH], cwd=repo_path)

    result.error = "Push failed after max retries"
    logger.error("Failed to push solution %s after %d attempts", solution_id, max_retries)
    return result
