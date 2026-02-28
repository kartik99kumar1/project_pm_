"""
Complete SQLAlchemy async models for Solution Repository Platform.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, List, Optional

from pgvector.sqlalchemy import Vector  # type: ignore[import-untyped]
from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import (
    AvailabilityStatus,
    ReviewDecision,
    SolutionStatus,
    SubmissionType,
    UserRole,
    ValidationJobStatus,
)
from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


# ─── Users ──────────────────────────────────────────────────────────
class User(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", create_constraint=True),
        nullable=False,
        default=UserRole.USER,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # relationships
    expert_profile: Mapped[Optional["Expert"]] = relationship(back_populates="user", uselist=False)
    solutions: Mapped[List["Solution"]] = relationship(back_populates="submitter")
    refresh_tokens: Mapped[List["RefreshToken"]] = relationship(back_populates="user")


# ─── Refresh Tokens ─────────────────────────────────────────────────
class RefreshToken(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="refresh_tokens")


# ─── Experts ────────────────────────────────────────────────────────
class Expert(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "experts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    domains: Mapped[list] = mapped_column(ARRAY(String), default=list, nullable=False)
    availability_status: Mapped[AvailabilityStatus] = mapped_column(
        Enum(AvailabilityStatus, name="availability_status", create_constraint=True),
        default=AvailabilityStatus.AVAILABLE,
        nullable=False,
    )
    max_pending: Mapped[int] = mapped_column(Integer, default=5, nullable=False)

    user: Mapped["User"] = relationship(back_populates="expert_profile")
    assigned_solutions: Mapped[List["Solution"]] = relationship(back_populates="assigned_expert")
    reviews: Mapped[List["ExpertReview"]] = relationship(back_populates="expert")


# ─── Solutions ──────────────────────────────────────────────────────
class Solution(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "solutions"

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    submitted_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    submission_type: Mapped[SubmissionType] = mapped_column(
        Enum(SubmissionType, name="submission_type", create_constraint=True), nullable=False
    )
    domain: Mapped[str] = mapped_column(String(200), index=True, nullable=False)
    status: Mapped[SolutionStatus] = mapped_column(
        Enum(SolutionStatus, name="solution_status", create_constraint=True),
        default=SolutionStatus.RECEIVED,
        index=True,
        nullable=False,
    )
    similarity_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    matched_solution_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("solutions.id", ondelete="SET NULL"), nullable=True
    )
    assigned_expert_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("experts.id", ondelete="SET NULL"), nullable=True
    )
    validation_report_json: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    execution_report_json: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    central_repo_path: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    central_repo_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # FTS column – populated via trigger / manual update
    search_vector = mapped_column(
        "search_vector",
        type_=Text,  # using tsvector via raw DDL; SA just stores it
        nullable=True,
    )

    submitter: Mapped["User"] = relationship(back_populates="solutions")
    assigned_expert: Mapped[Optional["Expert"]] = relationship(back_populates="assigned_solutions")
    files: Mapped[List["SolutionFile"]] = relationship(back_populates="solution")
    embeddings: Mapped[List["Embedding"]] = relationship(back_populates="solution")
    graph_meta: Mapped[Optional["SolutionGraph"]] = relationship(back_populates="solution", uselist=False)
    validation_jobs: Mapped[List["ValidationJob"]] = relationship(back_populates="solution")
    reviews: Mapped[List["ExpertReview"]] = relationship(back_populates="solution")

    __table_args__ = (
        Index("ix_solutions_created_at", "created_at"),
    )


# ─── Solution Files ────────────────────────────────────────────────
class SolutionFile(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "solution_files"

    solution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("solutions.id", ondelete="CASCADE"), nullable=False
    )
    path: Mapped[str] = mapped_column(String(1000), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    solution: Mapped["Solution"] = relationship(back_populates="files")


# ─── Embeddings ─────────────────────────────────────────────────────
class Embedding(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "embeddings"

    solution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("solutions.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    vector = mapped_column(Vector(3072), nullable=False)  # 3072 dims for text-embedding-3-large
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    solution: Mapped["Solution"] = relationship(back_populates="embeddings")

    __table_args__ = (
        Index("ix_embeddings_vector_hnsw", "vector", postgresql_using="hnsw",
              postgresql_with={"m": 16, "ef_construction": 64},
              postgresql_ops={"vector": "vector_cosine_ops"}),
    )


# ─── Solution Graph (MVP knowledge graph in SQL) ───────────────────
class SolutionGraph(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "solution_graph"

    solution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("solutions.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    language: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    framework: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    dependencies: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    tags: Mapped[Optional[list]] = mapped_column(ARRAY(String), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    solution: Mapped["Solution"] = relationship(back_populates="graph_meta")


# ─── Validation Jobs ───────────────────────────────────────────────
class ValidationJob(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "validation_jobs"

    solution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("solutions.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[ValidationJobStatus] = mapped_column(
        Enum(ValidationJobStatus, name="validation_job_status", create_constraint=True),
        default=ValidationJobStatus.PENDING,
        nullable=False,
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    retries_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    logs_json: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    solution: Mapped["Solution"] = relationship(back_populates="validation_jobs")


# ─── Expert Reviews ────────────────────────────────────────────────
class ExpertReview(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "expert_reviews"

    solution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("solutions.id", ondelete="CASCADE"), nullable=False
    )
    expert_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("experts.id", ondelete="CASCADE"), nullable=False
    )
    decision: Mapped[ReviewDecision] = mapped_column(
        Enum(ReviewDecision, name="review_decision", create_constraint=True), nullable=False
    )
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    solution: Mapped["Solution"] = relationship(back_populates="reviews")
    expert: Mapped["Expert"] = relationship(back_populates="reviews")


# ─── Audit Logs ─────────────────────────────────────────────────────
class AuditLog(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "audit_logs"

    actor_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(200), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    metadata_json: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


# ─── Notifications ──────────────────────────────────────────────────
class Notification(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "notifications"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
