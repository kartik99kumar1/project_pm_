"""
Celery tasks for async validation pipeline and central repo push.

All tasks use the sync DB session (Celery workers are sync).
Each task is idempotent: re-running with the same args produces the same outcome.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.core.enums import SolutionStatus, ValidationJobStatus
from app.core.logging import get_logger
from app.pipeline.graph import run_validation_pipeline
from app.pipeline.state import ValidationState
from app.workers.celery_app import celery_app

logger = get_logger(__name__)

# Sync DB session for Celery workers
_sync_engine = create_engine(settings.DATABASE_URL_SYNC, pool_size=5, max_overflow=5, pool_pre_ping=True)
SyncSession = sessionmaker(bind=_sync_engine)


def _get_sync_db() -> Session:
    return SyncSession()


@celery_app.task(
    bind=True,
    name="run_validation_pipeline",
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
)
def run_validation_pipeline_task(
    self,
    solution_id: str,
    job_id: str,
    workspace_path: str,
    github_url: str = "",
    snippet_code: str = "",
    snippet_filename: str = "main.py",
) -> dict:
    """
    Execute the full LangGraph validation pipeline for a solution.
    Updates DB with results, assigns expert, generates embeddings.
    """
    db = _get_sync_db()
    try:
        from app.models.models import Solution, ValidationJob, SolutionFile, SolutionGraph

        # Mark job as RUNNING
        job = db.execute(select(ValidationJob).where(ValidationJob.id == uuid.UUID(job_id))).scalar_one_or_none()
        if job:
            job.status = ValidationJobStatus.RUNNING
            job.started_at = datetime.now(timezone.utc)
            db.commit()

        # Get solution
        sol = db.execute(select(Solution).where(Solution.id == uuid.UUID(solution_id))).scalar_one_or_none()
        if not sol:
            logger.error("Solution %s not found", solution_id)
            return {"error": "Solution not found"}

        sol.status = SolutionStatus.VALIDATING
        db.commit()

        # Run ingestion if workspace has marker files
        ws = Path(workspace_path) if workspace_path else Path(f"/tmp/sol_{solution_id}")
        if not ws.exists():
            ws.mkdir(parents=True, exist_ok=True)

        from app.services.ingestion import run_ingestion

        # Write github_url / snippet to workspace so ingestion can find them
        if sol.submission_type.value == "GITHUB_URL" and github_url:
            (ws / ".github_url").write_text(github_url)
        elif sol.submission_type.value == "SNIPPET" and snippet_code:
            (ws / snippet_filename).write_text(snippet_code)

        ingestion = run_ingestion(
            solution_id,
            sol.submission_type.value,
            ws,
            github_url=github_url,
            snippet_filename=snippet_filename,
        )

        if not ingestion.success:
            sol.status = SolutionStatus.FAILED_VALIDATION
            sol.validation_report_json = {"ingestion_errors": ingestion.errors}
            if job:
                job.status = ValidationJobStatus.FAILED
                job.error_message = "; ".join(ingestion.errors)
                job.finished_at = datetime.now(timezone.utc)
            db.commit()
            return {"status": "FAILED_VALIDATION", "errors": ingestion.errors}

        # Store file manifest
        for entry in ingestion.manifest:
            sf = SolutionFile(
                solution_id=uuid.UUID(solution_id),
                path=entry.path,
                sha256=entry.sha256,
                size_bytes=entry.size_bytes,
            )
            db.add(sf)
        db.flush()

        # Build initial state and run pipeline
        state = ValidationState(
            solution_id=solution_id,
            job_id=job_id,
            workspace_path=str(ws),
            submission_type=sol.submission_type.value,
            status="VALIDATING",
            ingestion_manifest=[{"path": e.path, "sha256": e.sha256, "size": e.size_bytes} for e in ingestion.manifest],
            language_hints=ingestion.language_hints,
            detected_domain=sol.domain,
        )

        final_state = run_validation_pipeline(state)

        # Persist results to DB
        sol.status = SolutionStatus(final_state.status) if final_state.status in SolutionStatus.__members__ else SolutionStatus.FAILED_VALIDATION
        sol.validation_report_json = final_state.to_report()
        sol.execution_report_json = {
            "exit_code": final_state.execution_exit_code,
            "logs": final_state.execution_logs[:10000],
            "duration": final_state.execution_duration,
            "passed": final_state.execution_passed,
        }
        sol.similarity_score = final_state.similarity_score
        if final_state.matched_solution_id:
            try:
                sol.matched_solution_id = uuid.UUID(final_state.matched_solution_id)
            except ValueError:
                pass

        # Store solution graph metadata
        sg = SolutionGraph(
            solution_id=uuid.UUID(solution_id),
            language=final_state.graph_language,
            framework=final_state.graph_framework,
            dependencies=final_state.graph_dependencies,
            tags=final_state.graph_tags,
        )
        db.merge(sg)

        # Update job
        if job:
            job.status = ValidationJobStatus.SUCCEEDED if not final_state.failed else ValidationJobStatus.FAILED
            job.finished_at = datetime.now(timezone.utc)
            job.logs_json = final_state.to_report()
            if final_state.failed:
                job.error_message = final_state.failure_reason

        db.commit()

        # Async: generate embeddings (non-blocking best effort)
        try:
            import asyncio
            from app.services.embeddings import generate_and_store_embeddings
            from app.core.database import async_session_factory

            async def _embed():
                async with async_session_factory() as adb:
                    await generate_and_store_embeddings(adb, uuid.UUID(solution_id), ws)
                    await adb.commit()

            asyncio.run(_embed())
        except Exception as e:
            logger.error("Embedding generation failed (non-fatal): %s", str(e))

        # Async: duplicate check
        try:
            import asyncio
            from app.services.embeddings import check_duplicates
            from app.core.database import async_session_factory

            async def _dup_check():
                async with async_session_factory() as adb:
                    sim, matched = await check_duplicates(adb, uuid.UUID(solution_id), ws)
                    if sim > 0:
                        result = adb.execute(select(Solution).where(Solution.id == uuid.UUID(solution_id)))
                        s = result.scalar_one_or_none()
                        if s:
                            s.similarity_score = sim
                            if matched:
                                s.matched_solution_id = matched
                            await adb.commit()

            asyncio.run(_dup_check())
        except Exception as e:
            logger.error("Duplicate check failed (non-fatal): %s", str(e))

        # Expert assignment (if validation passed)
        if not final_state.failed:
            try:
                import asyncio
                from app.services.expert_assignment import assign_expert
                from app.core.database import async_session_factory

                async def _assign():
                    async with async_session_factory() as adb:
                        await assign_expert(adb, uuid.UUID(solution_id), sol.domain)
                        await adb.commit()

                asyncio.run(_assign())
            except Exception as e:
                logger.error("Expert assignment failed (non-fatal): %s", str(e))

            # Notify user
            try:
                import asyncio
                from app.services.notifications import notify_user
                from app.core.database import async_session_factory

                async def _notify():
                    async with async_session_factory() as adb:
                        await notify_user(adb, sol.submitted_by, "Solution validation complete", f"Solution '{sol.title}' has passed validation and is pending expert review.")
                        await adb.commit()

                asyncio.run(_notify())
            except Exception as e:
                logger.error("Notification failed (non-fatal): %s", str(e))
        else:
            # Notify user of failure
            try:
                import asyncio
                from app.services.notifications import notify_user
                from app.core.database import async_session_factory

                async def _notify_fail():
                    async with async_session_factory() as adb:
                        await notify_user(adb, sol.submitted_by, "Solution validation failed", f"Solution '{sol.title}' failed validation: {final_state.failure_reason}")
                        await adb.commit()

                asyncio.run(_notify_fail())
            except Exception as e:
                logger.error("Failure notification failed: %s", str(e))

        return final_state.to_report()

    except Exception as exc:
        logger.exception("Validation pipeline task failed: %s", str(exc))
        # Update job as failed
        try:
            job = db.execute(select(ValidationJob).where(ValidationJob.id == uuid.UUID(job_id))).scalar_one_or_none()
            if job:
                job.status = ValidationJobStatus.FAILED
                job.error_message = str(exc)[:1000]
                job.finished_at = datetime.now(timezone.utc)
                job.retries_count = (job.retries_count or 0) + 1
            db.commit()
        except Exception:
            db.rollback()
        raise self.retry(exc=exc)
    finally:
        db.close()


@celery_app.task(
    bind=True,
    name="push_to_central_repo",
    max_retries=3,
    default_retry_delay=60,
    acks_late=True,
)
def push_to_central_repo(self, solution_id: str) -> dict:
    """Push an approved solution to the central Git repository."""
    db = _get_sync_db()
    try:
        from app.models.models import Solution
        from app.services.git_ops import push_solution_to_central_repo

        sol = db.execute(select(Solution).where(Solution.id == uuid.UUID(solution_id))).scalar_one_or_none()
        if not sol:
            return {"error": "Solution not found"}

        if sol.status != SolutionStatus.APPROVED:
            return {"error": f"Solution not approved (status={sol.status.value})"}

        # Find workspace (may need to reconstruct from solution files)
        workspace = Path(f"/tmp/sol_{solution_id}")

        metadata = {
            "solution_id": str(sol.id),
            "title": sol.title,
            "description": sol.description,
            "domain": sol.domain,
            "submission_type": sol.submission_type.value,
            "submitted_by": str(sol.submitted_by),
            "approved_at": str(sol.approved_at),
        }
        validation_report = sol.validation_report_json or {}

        result = push_solution_to_central_repo(
            solution_id=solution_id,
            workspace_path=str(workspace),
            metadata=metadata,
            validation_report=validation_report,
        )

        if result.success:
            sol.central_repo_path = result.central_repo_path
            sol.central_repo_url = result.central_repo_url
            db.commit()

            # Notify user
            try:
                import asyncio
                from app.services.notifications import notify_user
                from app.core.database import async_session_factory

                async def _notify_push():
                    async with async_session_factory() as adb:
                        await notify_user(adb, sol.submitted_by, "Solution published!", f"Solution '{sol.title}' has been published to the central repository.")
                        await adb.commit()

                asyncio.run(_notify_push())
            except Exception as e:
                logger.error("Push notification failed: %s", str(e))

            return {"success": True, "url": result.central_repo_url}
        else:
            sol.status = SolutionStatus.PUSH_FAILED
            db.commit()
            logger.error("Central repo push failed: %s", result.error)
            raise self.retry(exc=RuntimeError(result.error))

    except Exception as exc:
        logger.exception("Push to central repo failed: %s", str(exc))
        try:
            sol = db.execute(select(Solution).where(Solution.id == uuid.UUID(solution_id))).scalar_one_or_none()
            if sol:
                sol.status = SolutionStatus.PUSH_FAILED
            db.commit()
        except Exception:
            db.rollback()
        raise self.retry(exc=exc)
    finally:
        db.close()
