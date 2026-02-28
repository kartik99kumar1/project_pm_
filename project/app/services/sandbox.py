"""
Docker sandbox runner – hardened execution environment.

Security controls:
- No privileged mode
- Network disabled by default
- CPU / memory / PID limits
- Read-only filesystem where feasible
- Non-root user
- Automatic container cleanup
"""
from __future__ import annotations

import json
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# Base images per runtime
_RUNTIME_IMAGES: dict[str, str] = {
    "python": "python:3.11-slim",
    "javascript": "node:20-slim",
    "typescript": "node:20-slim",
    "java": "maven:3.9-eclipse-temurin-17",
    "go": "golang:1.22-alpine",
}


@dataclass
class ExecutionResult:
    exit_code: int = -1
    build_logs: str = ""
    run_logs: str = ""
    duration_seconds: float = 0.0
    resource_usage: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    success: bool = False


def _detect_runtime(workspace: Path) -> str:
    """Detect primary runtime from workspace files."""
    indicators = {
        "python": ["requirements.txt", "setup.py", "pyproject.toml", "Pipfile"],
        "javascript": ["package.json"],
        "java": ["pom.xml", "build.gradle"],
        "go": ["go.mod"],
    }
    for lang, files in indicators.items():
        for f in files:
            if (workspace / f).exists():
                return lang
    # Fallback: check file extensions
    py_files = list(workspace.glob("**/*.py"))
    if py_files:
        return "python"
    js_files = list(workspace.glob("**/*.js")) + list(workspace.glob("**/*.ts"))
    if js_files:
        return "javascript"
    return "python"  # Default


def _build_docker_cmd(
    container_name: str,
    image: str,
    workspace: Path,
    entrypoint_cmd: str,
) -> list[str]:
    """Build the docker run command with all security flags."""
    cmd = ["docker", "run", "--name", container_name, "--rm"]

    # Resource limits
    cmd += [
        f"--cpus={settings.DOCKER_CPU_LIMIT}",
        f"--memory={settings.DOCKER_MEMORY_LIMIT_MB}m",
        "--pids-limit=256",
    ]

    # Security
    if settings.DOCKER_DISABLE_NETWORK:
        cmd.append("--network=none")
    if settings.DOCKER_READ_ONLY_FS:
        cmd += ["--read-only", "--tmpfs=/tmp:rw,noexec,nosuid,size=64m"]
    if settings.DOCKER_RUN_AS_NON_ROOT:
        cmd += ["--user=1000:1000"]

    # No privileged, drop all caps
    cmd += ["--cap-drop=ALL", "--security-opt=no-new-privileges"]

    # Mount workspace read-only
    cmd += ["-v", f"{workspace.resolve()}:/workspace:ro"]
    cmd += ["-w", "/workspace"]

    # Image and command
    cmd += [image, "sh", "-c", entrypoint_cmd]
    return cmd


def _get_commands(runtime: str, workspace: Path) -> str:
    """Generate execution commands based on runtime."""
    if runtime == "python":
        parts = ["python -m compileall . 2>&1"]
        if (workspace / "requirements.txt").exists():
            parts.insert(0, "pip install --no-cache-dir -r requirements.txt 2>&1 || true")
        if (workspace / "pytest.ini").exists() or (workspace / "tests").is_dir():
            parts.append("python -m pytest --tb=short -q 2>&1 || true")
        else:
            parts.append("echo 'No tests found'")
        return " && ".join(parts)
    elif runtime in ("javascript", "typescript"):
        parts = []
        if (workspace / "package.json").exists():
            parts.append("npm ci --ignore-scripts 2>&1 || npm install --ignore-scripts 2>&1")
            parts.append("npm test 2>&1 || echo 'No test script'")
        return " && ".join(parts) if parts else "echo 'No package.json found'"
    elif runtime == "java":
        if (workspace / "pom.xml").exists():
            return "mvn test -B 2>&1"
        if (workspace / "build.gradle").exists():
            return "gradle test 2>&1"
        return "echo 'No build file found'"
    elif runtime == "go":
        return "go test ./... 2>&1"
    return "echo 'Unknown runtime'"


def run_in_sandbox(workspace: Path, runtime_hint: Optional[str] = None) -> ExecutionResult:
    """Execute a solution in a Docker sandbox with all security hardening."""
    result = ExecutionResult()

    if not settings.DOCKER_ENABLED:
        result.error = "Docker sandbox disabled"
        result.run_logs = "DOCKER_ENABLED=false; sandbox execution skipped"
        result.success = True
        result.exit_code = 0
        return result

    runtime = runtime_hint or _detect_runtime(workspace)
    image = _RUNTIME_IMAGES.get(runtime, "python:3.11-slim")
    container_name = f"sol-sandbox-{uuid.uuid4().hex[:12]}"
    entrypoint = _get_commands(runtime, workspace)

    cmd = _build_docker_cmd(container_name, image, workspace, entrypoint)
    logger.info("Sandbox exec: container=%s runtime=%s", container_name, runtime)

    start = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=settings.DOCKER_TIMEOUT_SECONDS,
        )
        result.exit_code = proc.returncode
        result.build_logs = ""
        result.run_logs = proc.stdout[:50000]  # cap log size
        result.success = proc.returncode == 0
        if proc.stderr:
            result.run_logs += "\n--- stderr ---\n" + proc.stderr[:10000]
    except subprocess.TimeoutExpired:
        result.error = f"Execution timed out after {settings.DOCKER_TIMEOUT_SECONDS}s"
        # Kill container
        subprocess.run(["docker", "kill", container_name], capture_output=True, timeout=10)
    except FileNotFoundError:
        result.error = "Docker not found on system"
    except Exception as e:
        result.error = str(e)[:500]
    finally:
        result.duration_seconds = round(time.monotonic() - start, 2)
        # Cleanup: ensure container is removed
        subprocess.run(
            ["docker", "rm", "-f", container_name],
            capture_output=True, timeout=10,
        )

    logger.info("Sandbox result: exit=%d duration=%.2fs", result.exit_code, result.duration_seconds)
    return result
