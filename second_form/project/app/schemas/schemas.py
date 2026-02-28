"""
Pydantic request / response schemas for the Solution Repository Platform.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, Generic, List, Optional, TypeVar

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.enums import (
    AvailabilityStatus,
    ReviewDecision,
    SolutionStatus,
    SubmissionType,
    UserRole,
    ValidationJobStatus,
)

T = TypeVar("T")


# ── Envelope ────────────────────────────────────────────────────────
class ErrorDetail(BaseModel):
    code: str
    message: str
    details: Any = None


class ApiResponse(BaseModel, Generic[T]):
    success: bool
    data: Optional[T] = None
    error: Optional[ErrorDetail] = None
    request_id: Optional[str] = None


# ── Auth ────────────────────────────────────────────────────────────
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    role: UserRole
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Solutions ───────────────────────────────────────────────────────
class SolutionSubmitRequest(BaseModel):
    title: str = Field(max_length=500)
    description: Optional[str] = None
    submission_type: SubmissionType
    domain: Optional[str] = Field(default=None, max_length=200)
    github_url: Optional[str] = None
    snippet_code: Optional[str] = None
    snippet_filename: Optional[str] = None

    @field_validator("github_url")
    @classmethod
    def _validate_github(cls, v: Optional[str], info: Any) -> Optional[str]:
        if info.data.get("submission_type") == SubmissionType.GITHUB_URL and not v:
            raise ValueError("github_url required for GITHUB_URL submission")
        return v


class SolutionOut(BaseModel):
    id: uuid.UUID
    title: str
    description: Optional[str]
    submitted_by: uuid.UUID
    submission_type: SubmissionType
    domain: Optional[str] = None
    status: SolutionStatus
    similarity_score: Optional[float]
    matched_solution_id: Optional[uuid.UUID]
    assigned_expert_id: Optional[uuid.UUID]
    validation_report_json: Optional[Dict[str, Any]]
    execution_report_json: Optional[Dict[str, Any]]
    central_repo_path: Optional[str]
    central_repo_url: Optional[str]
    created_at: datetime
    updated_at: datetime
    approved_at: Optional[datetime]

    model_config = {"from_attributes": True}


class SolutionBrief(BaseModel):
    id: uuid.UUID
    title: str
    domain: Optional[str] = None
    status: SolutionStatus
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Expert ──────────────────────────────────────────────────────────
class ExpertCreate(BaseModel):
    user_email: EmailStr
    domains: List[str]
    max_pending: int = 5


class ExpertUpdate(BaseModel):
    domains: Optional[List[str]] = None
    availability_status: Optional[AvailabilityStatus] = None
    max_pending: Optional[int] = None


class ExpertOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    domains: List[str]
    availability_status: AvailabilityStatus
    max_pending: int
    created_at: datetime

    model_config = {"from_attributes": True}


class ReviewRequest(BaseModel):
    decision: ReviewDecision
    reason: Optional[str] = None


class ReviewOut(BaseModel):
    id: uuid.UUID
    solution_id: uuid.UUID
    expert_id: uuid.UUID
    decision: ReviewDecision
    reason: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


# ── Search ──────────────────────────────────────────────────────────
class SearchRequest(BaseModel):
    query: str = Field(max_length=500)
    mode: str = Field(default="hybrid", pattern="^(keyword|semantic|hybrid)$")
    domain: Optional[str] = None
    language: Optional[str] = None
    framework: Optional[str] = None
    tags: Optional[List[str]] = None
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
    keyword_weight: float = Field(default=0.4, ge=0.0, le=1.0)
    semantic_weight: float = Field(default=0.6, ge=0.0, le=1.0)
    sort_by: str = Field(default="best_match", pattern="^(best_match|newest)$")


class SearchResultItem(BaseModel):
    solution_id: uuid.UUID
    title: str
    domain: Optional[str] = None
    score: float
    matched_text: Optional[str] = None


class SearchResponse(BaseModel):
    items: List[SearchResultItem]
    total: int
    page: int
    page_size: int


# ── Validation Job ──────────────────────────────────────────────────
class ValidationJobOut(BaseModel):
    id: uuid.UUID
    solution_id: uuid.UUID
    status: ValidationJobStatus
    started_at: Optional[datetime]
    finished_at: Optional[datetime]
    retries_count: int
    error_message: Optional[str]

    model_config = {"from_attributes": True}


# ── Pagination ──────────────────────────────────────────────────────
class PaginatedResponse(BaseModel, Generic[T]):
    items: List[T]
    total: int
    page: int
    page_size: int


# ── Health ──────────────────────────────────────────────────────────
class HealthResponse(BaseModel):
    status: str
    version: str
    environment: str


class ReadyResponse(BaseModel):
    database: str
    redis: str
