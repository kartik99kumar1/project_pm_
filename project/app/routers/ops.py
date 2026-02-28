"""
Ops endpoints: health, ready, version, job status.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import _get_current_user
from app.models.models import ValidationJob, User
from app.schemas.schemas import HealthResponse, ReadyResponse, ValidationJobOut

router = APIRouter(tags=["Ops"])


@router.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(status="ok", version="1.0.0", environment=settings.APP_ENV)


@router.get("/ready", response_model=ReadyResponse)
async def ready(db: AsyncSession = Depends(get_db)):
    # Check DB
    db_status = "ok"
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        db_status = "unavailable"

    # Check Redis
    redis_status = "ok"
    try:
        import redis.asyncio as aioredis
        r = aioredis.from_url(settings.REDIS_URL)
        await r.ping()
        await r.aclose()
    except Exception:
        redis_status = "unavailable"

    return ReadyResponse(database=db_status, redis=redis_status)


@router.get("/version")
async def version():
    return {"version": "1.0.0", "app": settings.APP_NAME}


@router.get("/jobs/{job_id}", response_model=ValidationJobOut)
async def get_job_status(
    job_id: uuid.UUID,
    user: User = Depends(_get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(ValidationJob).where(ValidationJob.id == job_id))
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job
