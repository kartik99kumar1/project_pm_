"""
Expert assignment algorithm.

Strategy:
1. Match expert domain to solution domain
2. Filter by availability == AVAILABLE
3. Sort by current pending load (ascending)
4. Enforce max_pending limit
5. Fallback: leave unassigned (ADMIN queue)
"""
from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import AvailabilityStatus, SolutionStatus
from app.core.logging import get_logger
from app.models.models import Expert, Solution

logger = get_logger(__name__)


async def assign_expert(
    db: AsyncSession,
    solution_id: uuid.UUID,
    domain: str,
) -> Optional[uuid.UUID]:
    """
    Find and assign the best-fit expert for a solution.
    Returns the expert_id or None if no expert is available.
    """
    # Subquery: count of pending solutions per expert
    pending_count = (
        select(
            Solution.assigned_expert_id.label("expert_id"),
            func.count(Solution.id).label("pending"),
        )
        .where(Solution.status == SolutionStatus.PENDING_EXPERT_REVIEW)
        .group_by(Solution.assigned_expert_id)
        .subquery()
    )

    # Main query: available experts matching domain with spare capacity
    query = (
        select(Expert)
        .outerjoin(pending_count, Expert.id == pending_count.c.expert_id)
        .where(
            Expert.availability_status == AvailabilityStatus.AVAILABLE,
            Expert.domains.any(domain),
        )
        .having(
            func.coalesce(pending_count.c.pending, 0) < Expert.max_pending
        )
        .group_by(Expert.id, pending_count.c.pending)
        .order_by(func.coalesce(pending_count.c.pending, 0).asc())
        .limit(1)
    )

    result = await db.execute(query)
    expert = result.scalar_one_or_none()

    if expert:
        # Update solution with assignment
        sol_result = await db.execute(select(Solution).where(Solution.id == solution_id))
        sol = sol_result.scalar_one_or_none()
        if sol:
            sol.assigned_expert_id = expert.id
            sol.status = SolutionStatus.PENDING_EXPERT_REVIEW
            await db.flush()
            logger.info("Assigned expert=%s to solution=%s (domain=%s)", expert.id, solution_id, domain)
            return expert.id
    else:
        logger.warning("No available expert for domain='%s'; solution=%s goes to ADMIN queue", domain, solution_id)
        # Mark as pending review without expert (admin will handle)
        sol_result = await db.execute(select(Solution).where(Solution.id == solution_id))
        sol = sol_result.scalar_one_or_none()
        if sol:
            sol.status = SolutionStatus.PENDING_EXPERT_REVIEW
            await db.flush()

    return None
