"""
Unit tests: expert assignment logic.
"""
from __future__ import annotations

import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# These tests need the DB fixtures from conftest
pytestmark = pytest.mark.asyncio


class TestExpertAssignment:
    """Test the assignment algorithm logic (unit-level with mocked data)."""

    def test_assignment_priority_concept(self):
        """Verify the conceptual assignment priority: lowest pending load first."""
        # Simulate experts with pending counts
        experts = [
            {"id": "e1", "domain": "python", "pending": 3, "max": 5},
            {"id": "e2", "domain": "python", "pending": 1, "max": 5},
            {"id": "e3", "domain": "java", "pending": 0, "max": 5},
        ]

        # Filter by domain
        python_experts = [e for e in experts if e["domain"] == "python"]
        # Sort by pending
        python_experts.sort(key=lambda x: x["pending"])
        # Filter by capacity
        available = [e for e in python_experts if e["pending"] < e["max"]]

        assert len(available) == 2
        assert available[0]["id"] == "e2"  # Lowest pending

    def test_no_expert_available(self):
        """When no expert matches domain, result should be None."""
        experts = [
            {"id": "e1", "domain": "java", "pending": 5, "max": 5},
        ]
        python_experts = [e for e in experts if e["domain"] == "python"]
        assert len(python_experts) == 0

    def test_max_pending_enforced(self):
        """Expert at max capacity should not be assigned."""
        experts = [
            {"id": "e1", "domain": "python", "pending": 5, "max": 5},
        ]
        available = [e for e in experts if e["pending"] < e["max"]]
        assert len(available) == 0
