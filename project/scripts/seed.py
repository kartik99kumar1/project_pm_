"""
Seed script – creates an admin user and sample expert accounts.

Usage:
    python scripts/seed.py          # uses env vars from .env
    DATABASE_URL=postgresql+asyncpg://... python scripts/seed.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

# Ensure project root is on the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.enums import AvailabilityStatus, UserRole
from app.core.security import hash_password
from app.models.models import Expert, User


async def seed() -> None:
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        # ── Admin ────────────────────────────────────────────────
        stmt = select(User).where(User.email == "admin@company.com")
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is None:
            admin = User(
                id=uuid.uuid4(),
                email="admin@company.com",
                username="admin",
                hashed_password=hash_password("Admin@12345"),
                role=UserRole.admin,
                is_active=True,
            )
            session.add(admin)
            print("[+] Created admin user  →  admin@company.com / Admin@12345")
        else:
            admin = existing
            print("[=] Admin user already exists, skipping.")

        # ── Sample Experts ───────────────────────────────────────
        expert_definitions = [
            {
                "email": "alice.expert@company.com",
                "username": "alice_expert",
                "password": "Expert@111",
                "domains": ["python", "fastapi", "data-engineering"],
            },
            {
                "email": "bob.expert@company.com",
                "username": "bob_expert",
                "password": "Expert@222",
                "domains": ["javascript", "react", "node"],
            },
            {
                "email": "carol.expert@company.com",
                "username": "carol_expert",
                "password": "Expert@333",
                "domains": ["java", "spring", "devops"],
            },
        ]

        for defn in expert_definitions:
            stmt = select(User).where(User.email == defn["email"])
            user = (await session.execute(stmt)).scalar_one_or_none()
            if user is None:
                user = User(
                    id=uuid.uuid4(),
                    email=defn["email"],
                    username=defn["username"],
                    hashed_password=hash_password(defn["password"]),
                    role=UserRole.expert,
                    is_active=True,
                )
                session.add(user)
                await session.flush()  # populate user.id

                expert = Expert(
                    id=uuid.uuid4(),
                    user_id=user.id,
                    domains=defn["domains"],
                    availability=AvailabilityStatus.available,
                    max_pending=5,
                )
                session.add(expert)
                print(f"[+] Created expert  →  {defn['email']} / {defn['password']}")
            else:
                print(f"[=] Expert {defn['email']} already exists, skipping.")

        await session.commit()
        print("\n✓ Seeding complete.")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
