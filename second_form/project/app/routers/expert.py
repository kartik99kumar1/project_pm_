"""
Expert endpoints: pending list, solution detail, review, rerun-validation.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.database import get_db
from app.core.deps import require_expert
from app.core.enums import ReviewDecision, SolutionStatus, ValidationJobStatus
from app.models.models import Expert, ExpertReview, Solution, User, ValidationJob
from app.schemas.schemas import ReviewRequest, ReviewOut, SolutionOut

router = APIRouter(prefix="/expert", tags=["Expert"])


async def _get_expert(user: User, db: AsyncSession) -> Expert:
    result = await db.execute(select(Expert).where(Expert.user_id == user.id))
    expert = result.scalar_one_or_none()
    if not expert:
        raise HTTPException(status_code=403, detail="No expert profile found")
    return expert


@router.get("/pending", response_model=list[SolutionOut])
async def list_pending(
    user: User = Depends(require_expert),
    db: AsyncSession = Depends(get_db),
):
    expert = await _get_expert(user, db)
    result = await db.execute(
        select(Solution)
        .where(Solution.assigned_expert_id == expert.id, Solution.status == SolutionStatus.PENDING_EXPERT_REVIEW)
        .order_by(Solution.created_at.asc())
    )
    return result.scalars().all()


@router.get("/solution/{solution_id}", response_model=SolutionOut)
async def expert_solution_detail(
    solution_id: uuid.UUID,
    user: User = Depends(require_expert),
    db: AsyncSession = Depends(get_db),
):
    expert = await _get_expert(user, db)
    result = await db.execute(
        select(Solution).where(Solution.id == solution_id, Solution.assigned_expert_id == expert.id)
    )
    sol = result.scalar_one_or_none()
    if not sol:
        raise HTTPException(status_code=404, detail="Solution not found or not assigned to you")
    return sol


@router.post("/solution/{solution_id}/review", response_model=ReviewOut)
async def review_solution(
    solution_id: uuid.UUID,
    body: ReviewRequest,
    user: User = Depends(require_expert),
    db: AsyncSession = Depends(get_db),
):
    expert = await _get_expert(user, db)
    result = await db.execute(
        select(Solution).where(Solution.id == solution_id, Solution.assigned_expert_id == expert.id)
    )
    sol = result.scalar_one_or_none()
    if not sol:
        raise HTTPException(status_code=404, detail="Solution not found or not assigned")
    if sol.status != SolutionStatus.PENDING_EXPERT_REVIEW:
        raise HTTPException(status_code=400, detail="Solution not in pending review state")

    review = ExpertReview(
        solution_id=sol.id,
        expert_id=expert.id,
        decision=body.decision,
        reason=body.reason,
    )
    db.add(review)

    if body.decision == ReviewDecision.ACCEPT:
        sol.status = SolutionStatus.APPROVED
        from datetime import datetime, timezone
        sol.approved_at = datetime.now(timezone.utc)
        # Trigger central repo push async
        from app.workers.tasks import push_to_central_repo
        push_to_central_repo.delay(str(sol.id))
    else:
        sol.status = SolutionStatus.REJECTED

    await db.flush()
    await write_audit(
        db,
        actor_user_id=user.id,
        action=f"REVIEW_{body.decision.value}",
        entity_type="solution",
        entity_id=str(sol.id),
    )
    await db.refresh(review)
    return review


@router.post("/solution/{solution_id}/rerun-validation")
async def expert_rerun_validation(
    solution_id: uuid.UUID,
    user: User = Depends(require_expert),
    db: AsyncSession = Depends(get_db),
):
    expert = await _get_expert(user, db)
    result = await db.execute(
        select(Solution).where(Solution.id == solution_id, Solution.assigned_expert_id == expert.id)
    )
    sol = result.scalar_one_or_none()
    if not sol:
        raise HTTPException(status_code=404, detail="Solution not found or not assigned")

    sol.status = SolutionStatus.VALIDATING
    job = ValidationJob(solution_id=sol.id)
    db.add(job)
    await db.flush()
    await db.refresh(job)

    from app.workers.tasks import run_validation_pipeline_task
    run_validation_pipeline_task.delay(str(sol.id), str(job.id), "")

    await write_audit(db, actor_user_id=user.id, action="RERUN_VALIDATION", entity_type="solution", entity_id=str(sol.id))
    return {"success": True, "data": {"job_id": str(job.id)}, "error": None, "request_id": None}
