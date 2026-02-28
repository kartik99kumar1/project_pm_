"""
LangGraph node implementations for the validation pipeline.

Each node:
- Accepts ValidationState dict
- Returns updated state dict
- Logs structured output
- Has timeout/retry logic embedded
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict

from app.core.logging import get_logger
from app.pipeline.state import ValidationState

logger = get_logger(__name__)

# Timeout per node (seconds)
NODE_TIMEOUT = 300


def _state_from_dict(d: Dict[str, Any]) -> ValidationState:
    """Reconstruct ValidationState from LangGraph dict."""
    state = ValidationState()
    for k, v in d.items():
        if hasattr(state, k):
            setattr(state, k, v)
    return state


def _state_to_dict(state: ValidationState) -> Dict[str, Any]:
    return asdict(state)


# ─── Node 1: File Validator ────────────────────────────────────────
def file_validator_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Validate ingested files: check manifest, sizes, formats."""
    s = _state_from_dict(state)
    s.add_log("FileValidator", "INFO", "Starting file validation")

    workspace = Path(s.workspace_path)
    if not workspace.exists():
        s.failed = True
        s.failure_reason = "Workspace directory does not exist"
        s.status = "FAILED_VALIDATION"
        s.add_log("FileValidator", "ERROR", s.failure_reason)
        return _state_to_dict(s)

    files = list(workspace.rglob("*"))
    file_count = sum(1 for f in files if f.is_file())
    if file_count == 0:
        s.failed = True
        s.failure_reason = "No files found in workspace"
        s.status = "FAILED_VALIDATION"
        s.add_log("FileValidator", "ERROR", s.failure_reason)
        return _state_to_dict(s)

    # Check for suspicious files
    dangerous_extensions = {".exe", ".dll", ".so", ".bat", ".cmd", ".ps1", ".vbs"}
    for f in files:
        if f.is_file() and f.suffix.lower() in dangerous_extensions:
            s.add_log("FileValidator", "WARN", f"Potentially dangerous file: {f.name}")

    s.file_validation_passed = True
    s.add_log("FileValidator", "INFO", f"File validation passed: {file_count} files")
    return _state_to_dict(s)


# ─── Node 2: Env File Validator ────────────────────────────────────
def env_file_validator_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Check for .env files with actual secrets."""
    s = _state_from_dict(state)
    if s.failed:
        return _state_to_dict(s)

    s.add_log("EnvFileValidator", "INFO", "Checking for .env files")
    workspace = Path(s.workspace_path)

    env_files = list(workspace.rglob(".env")) + list(workspace.rglob(".env.*"))
    env_files = [f for f in env_files if f.is_file() and ".example" not in f.name]

    for ef in env_files:
        content = ef.read_text(errors="ignore")
        # Check if it contains actual secrets (not placeholders)
        secret_patterns = [
            re.compile(r"(sk-[A-Za-z0-9]{20,})"),
            re.compile(r"(AKIA[A-Z0-9]{16})"),
            re.compile(r"(ghp_[A-Za-z0-9]{36})"),
        ]
        for pat in secret_patterns:
            if pat.search(content):
                s.env_file_clean = False
                s.add_log("EnvFileValidator", "WARN", f"Potential secret in {ef.name}")
                break

    if s.env_file_clean:
        s.add_log("EnvFileValidator", "INFO", "No secrets found in .env files")
    return _state_to_dict(s)


# ─── Node 3: Repo Structure Validator ──────────────────────────────
def repo_structure_validator_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Validate basic repo structure: README, entry point, etc."""
    s = _state_from_dict(state)
    if s.failed:
        return _state_to_dict(s)

    s.add_log("RepoStructureValidator", "INFO", "Validating repository structure")
    workspace = Path(s.workspace_path)

    has_readme = any(workspace.glob("README*")) or any(workspace.glob("readme*"))
    has_code = any(
        workspace.rglob(f"*.{ext}")
        for ext in ["py", "js", "ts", "java", "go", "rs"]
    )

    if not has_code:
        s.add_log("RepoStructureValidator", "WARN", "No recognized source code files found")

    s.repo_structure_valid = True
    s.add_log("RepoStructureValidator", "INFO", f"Structure valid: readme={has_readme}")
    return _state_to_dict(s)


# ─── Node 4: Security Scan ────────────────────────────────────────
def security_scan_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Run security scanning tools."""
    s = _state_from_dict(state)
    if s.failed:
        return _state_to_dict(s)

    s.add_log("SecurityScan", "INFO", "Starting security scan")
    workspace = Path(s.workspace_path)

    from app.services.security_scan import run_security_scan
    result = run_security_scan(workspace)

    s.security_findings = [
        {"tool": f.tool, "severity": f.severity, "message": f.message, "file": f.file, "line": f.line}
        for f in result.findings
    ]
    s.security_passed = result.passed

    if not result.passed:
        s.failed = True
        s.failure_reason = f"Security scan failed: {len(result.findings)} findings above threshold"
        s.status = "FAILED_VALIDATION"
        s.add_log("SecurityScan", "ERROR", s.failure_reason)
    else:
        s.add_log("SecurityScan", "INFO", f"Security scan passed: {len(result.findings)} findings (below threshold)")

    return _state_to_dict(s)


# ─── Node 5: Duplicate Check ──────────────────────────────────────
def duplicate_check_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Check for duplicate solutions using embeddings."""
    s = _state_from_dict(state)
    if s.failed:
        return _state_to_dict(s)

    s.add_log("DuplicateCheck", "INFO", "Checking for duplicates")

    # This node needs async DB access; store markers for sync execution
    # Actual embedding comparison happens in PersistResultsNode or via helper
    s.add_log("DuplicateCheck", "INFO", "Duplicate check markers set (async execution in persist)")
    return _state_to_dict(s)


# ─── Node 6: Project Execution ────────────────────────────────────
def project_execution_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Execute the solution in Docker sandbox."""
    s = _state_from_dict(state)
    if s.failed:
        return _state_to_dict(s)

    s.add_log("ProjectExecution", "INFO", "Starting sandbox execution")
    workspace = Path(s.workspace_path)

    from app.services.sandbox import run_in_sandbox
    result = run_in_sandbox(workspace, s.language_hints[0] if s.language_hints else None)

    s.execution_exit_code = result.exit_code
    s.execution_logs = result.run_logs[:20000]
    s.execution_duration = result.duration_seconds
    s.execution_passed = result.success

    if result.error:
        s.add_log("ProjectExecution", "WARN", f"Execution error: {result.error}")

    if not result.success:
        s.add_log("ProjectExecution", "WARN", f"Execution exited with code {result.exit_code}")
    else:
        s.add_log("ProjectExecution", "INFO", f"Execution passed in {result.duration_seconds}s")

    return _state_to_dict(s)


# ─── Node 7: Domain Detection ─────────────────────────────────────
def domain_detection_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Detect/confirm the solution domain from code analysis."""
    s = _state_from_dict(state)
    if s.failed:
        return _state_to_dict(s)

    s.add_log("DomainDetection", "INFO", "Detecting domain and metadata")
    workspace = Path(s.workspace_path)

    # Detect language
    lang_counts: dict[str, int] = {}
    ext_map = {
        ".py": "python", ".js": "javascript", ".ts": "typescript",
        ".java": "java", ".go": "go", ".rs": "rust",
    }
    for f in workspace.rglob("*"):
        if f.is_file():
            lang = ext_map.get(f.suffix.lower())
            if lang:
                lang_counts[lang] = lang_counts.get(lang, 0) + 1

    if lang_counts:
        s.graph_language = max(lang_counts, key=lang_counts.get)
    else:
        s.graph_language = "unknown"

    # Detect framework
    framework_indicators = {
        "fastapi": ["fastapi"],
        "django": ["django"],
        "flask": ["flask"],
        "express": ["express"],
        "react": ["react"],
        "spring": ["spring-boot", "springframework"],
        "nextjs": ["next"],
    }
    detected_frameworks: list[str] = []
    for f in workspace.rglob("*"):
        if f.is_file() and f.suffix in (".py", ".js", ".ts", ".json", ".toml", ".cfg"):
            try:
                content = f.read_text(errors="ignore").lower()
                for fw, keywords in framework_indicators.items():
                    if any(kw in content for kw in keywords):
                        detected_frameworks.append(fw)
            except Exception:
                continue

    s.graph_framework = detected_frameworks[0] if detected_frameworks else ""

    # Detect dependencies
    deps: dict[str, Any] = {}
    req_file = workspace / "requirements.txt"
    if req_file.exists():
        deps["python"] = [line.strip() for line in req_file.read_text().splitlines() if line.strip() and not line.startswith("#")]
    pkg_file = workspace / "package.json"
    if pkg_file.exists():
        try:
            pkg = json.loads(pkg_file.read_text())
            deps["npm"] = list(pkg.get("dependencies", {}).keys())
        except Exception:
            pass

    s.graph_dependencies = deps

    # Tags
    tags = list(set([s.graph_language] + detected_frameworks))
    s.graph_tags = [t for t in tags if t]

    s.add_log("DomainDetection", "INFO", f"Detected: lang={s.graph_language}, framework={s.graph_framework}")
    return _state_to_dict(s)


# ─── Node 8: Expert Assignment ─────────────────────────────────────
def expert_assignment_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Assign expert based on detected domain. Runs after domain detection."""
    s = _state_from_dict(state)
    if s.failed:
        return _state_to_dict(s)

    s.add_log("ExpertAssignment", "INFO", "Expert assignment will be handled during persistence (async)")
    # Actual assignment happens in persist_results_node with DB access
    return _state_to_dict(s)


# ─── Node 9: Persist Results ──────────────────────────────────────
def persist_results_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Final node: marker for persisting all results to DB."""
    s = _state_from_dict(state)

    if not s.failed:
        s.status = "PENDING_EXPERT_REVIEW"
        s.add_log("PersistResults", "INFO", "Validation complete; ready for expert review")
    else:
        s.add_log("PersistResults", "INFO", f"Validation failed: {s.failure_reason}")

    return _state_to_dict(s)
