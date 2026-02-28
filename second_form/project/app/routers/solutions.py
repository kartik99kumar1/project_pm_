"""
User-facing endpoints: submit solution, list own, view, search, redirect.
"""
from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.database import get_db
from app.core.deps import _get_current_user, require_user
from app.core.enums import SolutionStatus, SubmissionType, UserRole
from app.core.rate_limit import check_rate_limit
from app.models.models import Solution, User, ValidationJob
from app.schemas.schemas import (
    PaginatedResponse,
    SearchRequest,
    SearchResponse,
    SolutionBrief,
    SolutionOut,
    SolutionSubmitRequest,
    ValidationJobOut,
)

router = APIRouter(prefix="/solutions", tags=["Solutions"])


@router.post("/submit", status_code=status.HTTP_202_ACCEPTED)
async def submit_solution(
    request: Request,
    body: SolutionSubmitRequest = Depends(),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    """Submit a solution for validation.  Returns job_id immediately."""
    await check_rate_limit(request)

    # Extract optional file from multipart form data.
    # We do NOT declare `file` in the signature because Swagger always sends
    # `-F 'file='` (empty string) even when no file is selected, which FastAPI
    # rejects as "Expected UploadFile, received: <class 'str'>".
    file: Optional[UploadFile] = None
    content_type = request.headers.get("content-type", "")
    if "multipart" in content_type:
        form = await request.form()
        f = form.get("file")
        if isinstance(f, UploadFile) and f.filename:
            file = f

    # Persist solution record
    sol = Solution(
        title=body.title,
        description=body.description,
        submitted_by=user.id,
        submission_type=body.submission_type,
        domain=body.domain,
        status=SolutionStatus.RECEIVED,
    )
    db.add(sol)
    await db.flush()
    await db.refresh(sol)

    # Persist uploaded file if ZIP / SINGLE_FILE
    workspace_dir = Path(tempfile.mkdtemp(prefix=f"sol_{sol.id}_"))
    if body.submission_type in (SubmissionType.ZIP, SubmissionType.SINGLE_FILE) and file:
        dest = workspace_dir / (file.filename or "upload")
        dest.write_bytes(await file.read())
    elif body.submission_type == SubmissionType.SNIPPET and body.snippet_code:
        fname = body.snippet_filename or "main.py"
        (workspace_dir / fname).write_text(body.snippet_code)
    elif body.submission_type == SubmissionType.GITHUB_URL:
        # store URL; clone happens in pipeline
        (workspace_dir / ".github_url").write_text(body.github_url or "")
    else:
        if body.submission_type in (SubmissionType.ZIP, SubmissionType.SINGLE_FILE) and not file:
            raise HTTPException(status_code=422, detail="File upload required for ZIP/SINGLE_FILE")

    # Create validation job
    job = ValidationJob(solution_id=sol.id)
    db.add(job)
    await db.flush()
    await db.refresh(job)

    await write_audit(
        db,
        actor_user_id=user.id,
        action="SUBMIT_SOLUTION",
        entity_type="solution",
        entity_id=str(sol.id),
    )

    # Dispatch async validation
    from app.workers.tasks import run_validation_pipeline_task

    run_validation_pipeline_task.delay(
        str(sol.id),
        str(job.id),
        str(workspace_dir),
        github_url=body.github_url or "",
        snippet_code=body.snippet_code or "",
        snippet_filename=body.snippet_filename or "main.py",
    )

    return {
        "success": True,
        "data": {"solution_id": str(sol.id), "job_id": str(job.id)},
        "error": None,
        "request_id": None,
    }


@router.get("/my", response_model=PaginatedResponse[SolutionBrief])
async def list_my_solutions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    base = select(Solution).where(Solution.submitted_by == user.id)
    total_q = select(func.count()).select_from(base.subquery())
    total = (await db.execute(total_q)).scalar() or 0

    rows = await db.execute(
        base.order_by(Solution.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    items = [SolutionBrief.model_validate(r) for r in rows.scalars().all()]
    return PaginatedResponse(items=items, total=total, page=page, page_size=page_size)


@router.get("/search", response_model=SearchResponse)
async def search_solutions(
    request: Request,
    params: SearchRequest = Depends(),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    await check_rate_limit(request)
    from app.services.search import hybrid_search

    return await hybrid_search(db, params)


@router.get("/{solution_id}", response_model=SolutionOut)
async def get_solution(
    solution_id: uuid.UUID,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Solution).where(Solution.id == solution_id))
    sol = result.scalar_one_or_none()
    if not sol:
        raise HTTPException(status_code=404, detail="Solution not found")
    # Owner or admin can view any; others only approved
    if sol.submitted_by != user.id and user.role not in (UserRole.ADMIN, UserRole.EXPERT):
        if sol.status != SolutionStatus.APPROVED:
            raise HTTPException(status_code=403, detail="Not authorized to view this solution")
    return sol


@router.get("/{solution_id}/redirect")
async def redirect_to_repo(
    solution_id: uuid.UUID,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Solution).where(Solution.id == solution_id))
    sol = result.scalar_one_or_none()
    if not sol or not sol.central_repo_url:
        raise HTTPException(status_code=404, detail="Central repo URL not available")
    return {"success": True, "data": {"central_repo_url": sol.central_repo_url}, "error": None, "request_id": None}
