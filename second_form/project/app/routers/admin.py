"""
Admin endpoints: manage experts, override solutions, rerun validation, config.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import require_admin
from app.core.enums import SolutionStatus, UserRole, ValidationJobStatus
from app.models.models import Expert, Solution, User, ValidationJob
from app.schemas.schemas import (
    ExpertCreate,
    ExpertOut,
    ExpertUpdate,
    PaginatedResponse,
    SolutionOut,
)

router = APIRouter(prefix="/admin", tags=["Admin"])


@router.post("/experts", response_model=ExpertOut, status_code=201)
async def create_expert(
    body: ExpertCreate,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.email == body.user_email))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    existing = await db.execute(select(Expert).where(Expert.user_id == user.id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Expert profile already exists")

    user.role = UserRole.EXPERT
    expert = Expert(user_id=user.id, domains=body.domains, max_pending=body.max_pending)
    db.add(expert)
    await db.flush()
    await db.refresh(expert)

    await write_audit(db, actor_user_id=admin.id, action="CREATE_EXPERT", entity_type="expert", entity_id=str(expert.id))
    return expert


@router.patch("/experts/{expert_id}", response_model=ExpertOut)
async def update_expert(
    expert_id: uuid.UUID,
    body: ExpertUpdate,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Expert).where(Expert.id == expert_id))
    expert = result.scalar_one_or_none()
    if not expert:
        raise HTTPException(status_code=404, detail="Expert not found")

    if body.domains is not None:
        expert.domains = body.domains
    if body.availability_status is not None:
        expert.availability_status = body.availability_status
    if body.max_pending is not None:
        expert.max_pending = body.max_pending

    await db.flush()
    await db.refresh(expert)
    await write_audit(db, actor_user_id=admin.id, action="UPDATE_EXPERT", entity_type="expert", entity_id=str(expert.id))
    return expert


@router.get("/solutions", response_model=PaginatedResponse[SolutionOut])
async def list_all_solutions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: str | None = Query(None, alias="status"),
    domain: str | None = None,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    base = select(Solution)
    if status_filter:
        base = base.where(Solution.status == status_filter)
    if domain:
        base = base.where(Solution.domain == domain)

    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar() or 0
    rows = await db.execute(
        base.order_by(Solution.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    items = list(rows.scalars().all())
    return PaginatedResponse(items=items, total=total, page=page, page_size=page_size)


@router.post("/solutions/{solution_id}/override-approve")
async def override_approve(
    solution_id: uuid.UUID,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Solution).where(Solution.id == solution_id))
    sol = result.scalar_one_or_none()
    if not sol:
        raise HTTPException(status_code=404, detail="Solution not found")

    from datetime import datetime, timezone
    sol.status = SolutionStatus.APPROVED
    sol.approved_at = datetime.now(timezone.utc)
    await db.flush()

    from app.workers.tasks import push_to_central_repo
    push_to_central_repo.delay(str(sol.id))

    await write_audit(db, actor_user_id=admin.id, action="OVERRIDE_APPROVE", entity_type="solution", entity_id=str(sol.id))
    return {"success": True, "data": {"status": "APPROVED"}, "error": None, "request_id": None}


@router.post("/solutions/{solution_id}/override-reject")
async def override_reject(
    solution_id: uuid.UUID,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Solution).where(Solution.id == solution_id))
    sol = result.scalar_one_or_none()
    if not sol:
        raise HTTPException(status_code=404, detail="Solution not found")
    sol.status = SolutionStatus.REJECTED
    await db.flush()
    await write_audit(db, actor_user_id=admin.id, action="OVERRIDE_REJECT", entity_type="solution", entity_id=str(sol.id))
    return {"success": True, "data": {"status": "REJECTED"}, "error": None, "request_id": None}


@router.post("/solutions/{solution_id}/rerun-validation")
async def admin_rerun_validation(
    solution_id: uuid.UUID,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Solution).where(Solution.id == solution_id))
    sol = result.scalar_one_or_none()
    if not sol:
        raise HTTPException(status_code=404, detail="Solution not found")

    sol.status = SolutionStatus.VALIDATING
    job = ValidationJob(solution_id=sol.id)
    db.add(job)
    await db.flush()
    await db.refresh(job)

    from app.workers.tasks import run_validation_pipeline_task
    run_validation_pipeline_task.delay(str(sol.id), str(job.id), "")

    await write_audit(db, actor_user_id=admin.id, action="ADMIN_RERUN_VALIDATION", entity_type="solution", entity_id=str(sol.id))
    return {"success": True, "data": {"job_id": str(job.id)}, "error": None, "request_id": None}


@router.get("/config")
async def get_config(admin: User = Depends(require_admin)):
    return {"success": True, "data": settings.redacted_dict(), "error": None, "request_id": None}
