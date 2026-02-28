"""
API integration tests using FastAPI TestClient.
Tests mock Docker, Git, and embedding operations.
"""
from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.enums import UserRole
from app.core.security import create_access_token, hash_password
from app.models.models import User


class TestHealthEndpoints:
    def test_health(self, client: TestClient):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"

    def test_version(self, client: TestClient):
        resp = client.get("/version")
        assert resp.status_code == 200
        assert "version" in resp.json()


class TestAuthEndpoints:
    def test_register_success(self, client: TestClient):
        resp = client.post("/auth/register", json={
            "email": "test@example.com",
            "password": "SecureP@ss123",
        })
        assert resp.status_code == 201
        data = resp.json()
        assert data["email"] == "test@example.com"
        assert data["role"] == "USER"

    def test_register_duplicate(self, client: TestClient):
        payload = {"email": "dup@example.com", "password": "SecureP@ss123"}
        client.post("/auth/register", json=payload)
        resp = client.post("/auth/register", json=payload)
        assert resp.status_code == 409

    def test_register_weak_password(self, client: TestClient):
        resp = client.post("/auth/register", json={
            "email": "weak@example.com",
            "password": "short",
        })
        assert resp.status_code == 422

    def test_login_success(self, client: TestClient):
        client.post("/auth/register", json={
            "email": "login@example.com",
            "password": "SecureP@ss123",
        })
        resp = client.post("/auth/login", json={
            "email": "login@example.com",
            "password": "SecureP@ss123",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert "refresh_token" in data

    def test_login_wrong_password(self, client: TestClient):
        client.post("/auth/register", json={
            "email": "wrong@example.com",
            "password": "SecureP@ss123",
        })
        resp = client.post("/auth/login", json={
            "email": "wrong@example.com",
            "password": "WrongPassword",
        })
        assert resp.status_code == 401

    def test_me_unauthorized(self, client: TestClient):
        resp = client.get("/auth/me")
        assert resp.status_code in (401, 403)

    def test_me_authorized(self, client: TestClient):
        # Register + login
        client.post("/auth/register", json={
            "email": "me@example.com",
            "password": "SecureP@ss123",
        })
        login_resp = client.post("/auth/login", json={
            "email": "me@example.com",
            "password": "SecureP@ss123",
        })
        token = login_resp.json()["access_token"]
        resp = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        assert resp.json()["email"] == "me@example.com"


class TestSolutionEndpoints:
    def _get_auth_header(self, client: TestClient, email: str = "sol@example.com") -> dict:
        client.post("/auth/register", json={"email": email, "password": "SecureP@ss123"})
        resp = client.post("/auth/login", json={"email": email, "password": "SecureP@ss123"})
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    @patch("app.workers.tasks.run_validation_pipeline")
    def test_submit_snippet(self, mock_task, client: TestClient):
        mock_task.delay = MagicMock()
        headers = self._get_auth_header(client)
        resp = client.post(
            "/solutions/submit",
            data={
                "title": "Test Solution",
                "submission_type": "SNIPPET",
                "domain": "python",
                "snippet_code": "print('hello')",
            },
            headers=headers,
        )
        assert resp.status_code == 202
        data = resp.json()
        assert data["success"] is True
        assert "solution_id" in data["data"]
        assert "job_id" in data["data"]
        mock_task.delay.assert_called_once()

    def test_my_solutions_empty(self, client: TestClient):
        headers = self._get_auth_header(client, "empty@example.com")
        resp = client.get("/solutions/my", headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["total"] == 0


class TestAdminEndpoints:
    def test_admin_config_forbidden_for_user(self, client: TestClient):
        client.post("/auth/register", json={"email": "nonadmin@example.com", "password": "SecureP@ss123"})
        resp = client.post("/auth/login", json={"email": "nonadmin@example.com", "password": "SecureP@ss123"})
        token = resp.json()["access_token"]
        resp = client.get("/admin/config", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 403
