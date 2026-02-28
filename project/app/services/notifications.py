"""
Notification service – MVP internal mechanism.

Stores notifications in DB table. Provides interface for future email integration.
"""
from __future__ import annotations

import uuid
from typing import Optional, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.models import Notification

logger = get_logger(__name__)


class NotificationSender(Protocol):
    """Protocol for pluggable notification backends (email, Slack, etc.)."""

    async def send(self, user_id: uuid.UUID, title: str, body: str) -> None:
        ...


class InternalNotificationSender:
    """Default: store notifications in the DB."""

    def __init__(self, db: AsyncSession):
        self._db = db

    async def send(self, user_id: uuid.UUID, title: str, body: str) -> None:
        notif = Notification(user_id=user_id, title=title, body=body)
        self._db.add(notif)
        await self._db.flush()
        logger.info("Notification stored: user=%s title=%s", user_id, title)


class EmailNotificationSender:
    """Stub for future email integration."""

    async def send(self, user_id: uuid.UUID, title: str, body: str) -> None:
        # Implement with SMTP / SendGrid / SES when ready
        logger.info("EMAIL STUB: would send to user=%s: %s", user_id, title)


async def notify_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    title: str,
    body: str = "",
) -> None:
    """Send notification via all configured channels."""
    # Always store internally
    internal = InternalNotificationSender(db)
    await internal.send(user_id, title, body)

    # Optional: email stub
    # email = EmailNotificationSender()
    # await email.send(user_id, title, body)
