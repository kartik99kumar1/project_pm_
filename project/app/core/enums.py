"""
Enums shared across models, schemas, and business logic.
"""
from __future__ import annotations

import enum


class UserRole(str, enum.Enum):
    USER = "USER"
    EXPERT = "EXPERT"
    ADMIN = "ADMIN"


class AvailabilityStatus(str, enum.Enum):
    AVAILABLE = "AVAILABLE"
    BUSY = "BUSY"
    OFFLINE = "OFFLINE"


class SubmissionType(str, enum.Enum):
    GITHUB_URL = "GITHUB_URL"
    ZIP = "ZIP"
    SNIPPET = "SNIPPET"
    SINGLE_FILE = "SINGLE_FILE"


class SolutionStatus(str, enum.Enum):
    RECEIVED = "RECEIVED"
    VALIDATING = "VALIDATING"
    FAILED_VALIDATION = "FAILED_VALIDATION"
    PENDING_EXPERT_REVIEW = "PENDING_EXPERT_REVIEW"
    REJECTED = "REJECTED"
    APPROVED = "APPROVED"
    PUSH_FAILED = "PUSH_FAILED"


class ValidationJobStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class ReviewDecision(str, enum.Enum):
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
