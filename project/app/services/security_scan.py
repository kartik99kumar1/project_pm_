"""
Security scanning: Bandit (Python), Trivy (optional), custom secret detection.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# Severity threshold – fail if any finding at or above this level
_SEVERITY_ORDER = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
_FAIL_THRESHOLD = "HIGH"  # configurable later


@dataclass
class SecurityFinding:
    tool: str
    severity: str
    message: str
    file: str = ""
    line: int = 0


@dataclass
class SecurityScanResult:
    findings: List[SecurityFinding] = field(default_factory=list)
    passed: bool = True
    summary: Dict[str, int] = field(default_factory=dict)
    raw_reports: Dict[str, Any] = field(default_factory=dict)


# ── Custom Secret Patterns ──────────────────────────────────────────
_SECRET_PATTERNS = [
    (re.compile(r"(?:api[_-]?key|apikey)\s*[:=]\s*['\"]?([A-Za-z0-9_\-]{20,})", re.I), "API Key"),
    (re.compile(r"(?:secret|password|passwd|pwd)\s*[:=]\s*['\"]?([^\s'\"]{8,})", re.I), "Secret/Password"),
    (re.compile(r"(sk-[A-Za-z0-9]{20,})", re.I), "OpenAI API Key"),
    (re.compile(r"(ghp_[A-Za-z0-9]{36})", re.I), "GitHub Token"),
    (re.compile(r"(AKIA[A-Z0-9]{16})", re.I), "AWS Access Key"),
    (re.compile(r"-----BEGIN (?:RSA |DSA |EC |OPENSSH )?PRIVATE KEY-----", re.I), "Private Key"),
    (re.compile(r"(eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})", re.I), "JWT Token"),
]


def _run_custom_checks(workspace: Path) -> List[SecurityFinding]:
    """Scan files for hardcoded secrets, keys, tokens."""
    findings: list[SecurityFinding] = []
    for fpath in workspace.rglob("*"):
        if fpath.is_file() and fpath.stat().st_size < 1_000_000:
            # Skip binary files
            try:
                content = fpath.read_text(errors="ignore")
            except Exception:
                continue
            for pattern, label in _SECRET_PATTERNS:
                for match in pattern.finditer(content):
                    line_num = content[:match.start()].count("\n") + 1
                    findings.append(SecurityFinding(
                        tool="custom",
                        severity="HIGH",
                        message=f"Potential {label} found",
                        file=str(fpath.relative_to(workspace)),
                        line=line_num,
                    ))
    return findings


def _run_bandit(workspace: Path) -> tuple[list[SecurityFinding], dict]:
    """Run Bandit on Python files."""
    findings: list[SecurityFinding] = []
    raw: dict = {}
    py_files = list(workspace.rglob("*.py"))
    if not py_files:
        return findings, raw

    try:
        proc = subprocess.run(
            ["bandit", "-r", str(workspace), "-f", "json", "-q"],
            capture_output=True, text=True, timeout=120,
        )
        raw = json.loads(proc.stdout) if proc.stdout else {}
        for result in raw.get("results", []):
            severity = result.get("issue_severity", "LOW").upper()
            findings.append(SecurityFinding(
                tool="bandit",
                severity=severity,
                message=result.get("issue_text", ""),
                file=result.get("filename", ""),
                line=result.get("line_number", 0),
            ))
    except FileNotFoundError:
        logger.warning("Bandit not installed; skipping Python security scan")
    except subprocess.TimeoutExpired:
        logger.warning("Bandit timed out")
    except Exception as e:
        logger.error("Bandit error: %s", str(e))

    return findings, raw


def _run_trivy(workspace: Path) -> tuple[list[SecurityFinding], dict]:
    """Run Trivy filesystem scan (optional)."""
    findings: list[SecurityFinding] = []
    raw: dict = {}
    try:
        proc = subprocess.run(
            ["trivy", "fs", "--format", "json", "--severity", "HIGH,CRITICAL", str(workspace)],
            capture_output=True, text=True, timeout=180,
        )
        raw = json.loads(proc.stdout) if proc.stdout else {}
        for target_result in raw.get("Results", []):
            for vuln in target_result.get("Vulnerabilities", []):
                findings.append(SecurityFinding(
                    tool="trivy",
                    severity=vuln.get("Severity", "UNKNOWN").upper(),
                    message=f"{vuln.get('VulnerabilityID', '')}: {vuln.get('Title', '')}",
                    file=target_result.get("Target", ""),
                ))
    except FileNotFoundError:
        logger.info("Trivy not installed; skipping dependency scan")
    except subprocess.TimeoutExpired:
        logger.warning("Trivy timed out")
    except Exception as e:
        logger.error("Trivy error: %s", str(e))

    return findings, raw


def run_security_scan(workspace: Path) -> SecurityScanResult:
    """Run all security scans and aggregate results."""
    result = SecurityScanResult()

    # Custom checks
    custom = _run_custom_checks(workspace)
    result.findings.extend(custom)

    # Bandit
    bandit_findings, bandit_raw = _run_bandit(workspace)
    result.findings.extend(bandit_findings)
    result.raw_reports["bandit"] = bandit_raw

    # Trivy (optional)
    trivy_findings, trivy_raw = _run_trivy(workspace)
    result.findings.extend(trivy_findings)
    if trivy_raw:
        result.raw_reports["trivy"] = trivy_raw

    # Compute summary
    for f in result.findings:
        result.summary[f.severity] = result.summary.get(f.severity, 0) + 1

    # Determine pass/fail
    threshold_value = _SEVERITY_ORDER.get(_FAIL_THRESHOLD, 3)
    for finding in result.findings:
        if _SEVERITY_ORDER.get(finding.severity, 0) >= threshold_value:
            result.passed = False
            break

    logger.info("Security scan complete: %d findings, passed=%s", len(result.findings), result.passed)
    return result
