"""
LangGraph validation pipeline – graph build, compile, and visualization.

Uses LangGraph's StateGraph to wire validation nodes with conditional edges.
Short-circuits on failure to generate failure report promptly.
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Dict, Literal

from langgraph.graph import END, StateGraph

from app.pipeline.nodes import (
    domain_detection_node,
    duplicate_check_node,
    env_file_validator_node,
    expert_assignment_node,
    file_validator_node,
    persist_results_node,
    project_execution_node,
    repo_structure_validator_node,
    security_scan_node,
)
from app.pipeline.state import ValidationState


def _should_continue(state: Dict[str, Any]) -> Literal["continue", "fail"]:
    """Conditional edge: if state.failed, short-circuit to persist."""
    if state.get("failed", False):
        return "fail"
    return "continue"


def build_validation_graph() -> StateGraph:
    """
    Build the LangGraph validation pipeline.

    Flow:
        FileValidator → EnvFileValidator → RepoStructureValidator
        → SecurityScan → DuplicateCheck → ProjectExecution
        → DomainDetection → ExpertAssignment → PersistResults
    Each node can short-circuit to PersistResults on failure.
    """
    graph = StateGraph(dict)

    # Add nodes
    graph.add_node("file_validator", file_validator_node)
    graph.add_node("env_file_validator", env_file_validator_node)
    graph.add_node("repo_structure_validator", repo_structure_validator_node)
    graph.add_node("security_scan", security_scan_node)
    graph.add_node("duplicate_check", duplicate_check_node)
    graph.add_node("project_execution", project_execution_node)
    graph.add_node("domain_detection", domain_detection_node)
    graph.add_node("expert_assignment", expert_assignment_node)
    graph.add_node("persist_results", persist_results_node)

    # Set entry point
    graph.set_entry_point("file_validator")

    # Conditional edges (short-circuit on failure)
    graph.add_conditional_edges("file_validator", _should_continue, {
        "continue": "env_file_validator",
        "fail": "persist_results",
    })
    graph.add_conditional_edges("env_file_validator", _should_continue, {
        "continue": "repo_structure_validator",
        "fail": "persist_results",
    })
    graph.add_conditional_edges("repo_structure_validator", _should_continue, {
        "continue": "security_scan",
        "fail": "persist_results",
    })
    graph.add_conditional_edges("security_scan", _should_continue, {
        "continue": "duplicate_check",
        "fail": "persist_results",
    })
    graph.add_conditional_edges("duplicate_check", _should_continue, {
        "continue": "project_execution",
        "fail": "persist_results",
    })
    graph.add_conditional_edges("project_execution", _should_continue, {
        "continue": "domain_detection",
        "fail": "persist_results",
    })
    graph.add_conditional_edges("domain_detection", _should_continue, {
        "continue": "expert_assignment",
        "fail": "persist_results",
    })
    graph.add_edge("expert_assignment", "persist_results")
    graph.add_edge("persist_results", END)

    return graph


def compile_validation_graph():
    """Compile the graph for execution."""
    graph = build_validation_graph()
    return graph.compile()


def run_validation_pipeline(state: ValidationState) -> ValidationState:
    """Execute the full validation pipeline synchronously."""
    compiled = compile_validation_graph()
    initial = asdict(state)
    result = compiled.invoke(initial)
    # Reconstruct state
    final = ValidationState()
    for k, v in result.items():
        if hasattr(final, k):
            setattr(final, k, v)
    return final


def export_graph_mermaid() -> str:
    """Export the validation graph as a Mermaid diagram."""
    return """
graph TD
    A[FileValidator] -->|pass| B[EnvFileValidator]
    A -->|fail| I[PersistResults]
    B -->|pass| C[RepoStructureValidator]
    B -->|fail| I
    C -->|pass| D[SecurityScan]
    C -->|fail| I
    D -->|pass| E[DuplicateCheck]
    D -->|fail| I
    E -->|pass| F[ProjectExecution]
    E -->|fail| I
    F -->|pass| G[DomainDetection]
    F -->|fail| I
    G -->|pass| H[ExpertAssignment]
    G -->|fail| I
    H --> I[PersistResults]
    I --> J((END))
"""
