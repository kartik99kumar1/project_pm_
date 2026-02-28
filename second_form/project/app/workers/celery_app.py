"""
Celery application instance.

Design choice: Celery + Redis over FastAPI BackgroundTasks because:
- Jobs survive app restarts (broker persistence)
- Built-in retry/backoff
- Distributed workers can scale independently
- Proper result backend for job status queries
- Dead-letter queues and task revocation
"""
from __future__ import annotations

from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "solution_repo",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_reject_on_worker_lost=True,
    broker_connection_retry_on_startup=True,
    # Retry defaults
    task_default_retry_delay=30,
    task_max_retries=3,
)
