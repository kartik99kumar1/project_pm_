"""
Typed state model for the LangGraph validation pipeline.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class LogEntry:
    node: str
    level: str  # INFO, WARN, ERROR
    message: str
    data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ValidationState:
    """Mutable state threaded through every LangGraph node."""

    solution_id: str = ""
    job_id: str = ""
    workspace_path: str = ""
    submission_type: str = ""

    # Pipeline status
    status: str = "RECEIVED"  # matches SolutionStatus values
    failed: bool = False
    failure_reason: str = ""

    # Structured logs from every node
    logs: List[LogEntry] = field(default_factory=list)

    # Reports accumulated through pipeline
    ingestion_manifest: List[Dict[str, Any]] = field(default_factory=list)
    language_hints: List[str] = field(default_factory=list)
    detected_domain: str = ""

    # Validation results
    file_validation_passed: bool = False
    env_file_clean: bool = True
    repo_structure_valid: bool = False
    security_findings: List[Dict[str, Any]] = field(default_factory=list)
    security_passed: bool = True

    # Duplicate detection
    similarity_score: float = 0.0
    matched_solution_id: Optional[str] = None
    is_duplicate: bool = False

    # Execution
    execution_exit_code: int = -1
    execution_logs: str = ""
    execution_duration: float = 0.0
    execution_passed: bool = False

    # Assignment
    assigned_expert_id: Optional[str] = None

    # Knowledge graph
    graph_language: str = ""
    graph_framework: str = ""
    graph_dependencies: Dict[str, Any] = field(default_factory=dict)
    graph_tags: List[str] = field(default_factory=list)

    def add_log(self, node: str, level: str, message: str, **data: Any) -> None:
        self.logs.append(LogEntry(node=node, level=level, message=message, data=data))

    def to_report(self) -> Dict[str, Any]:
        return {
            "solution_id": self.solution_id,
            "status": self.status,
            "failed": self.failed,
            "failure_reason": self.failure_reason,
            "file_validation_passed": self.file_validation_passed,
            "env_file_clean": self.env_file_clean,
            "repo_structure_valid": self.repo_structure_valid,
            "security_passed": self.security_passed,
            "security_findings_count": len(self.security_findings),
            "similarity_score": self.similarity_score,
            "matched_solution_id": self.matched_solution_id,
            "is_duplicate": self.is_duplicate,
            "execution_exit_code": self.execution_exit_code,
            "execution_duration": self.execution_duration,
            "execution_passed": self.execution_passed,
            "assigned_expert_id": self.assigned_expert_id,
            "detected_domain": self.detected_domain,
            "logs": [{"node": l.node, "level": l.level, "message": l.message} for l in self.logs[-50:]],
        }
