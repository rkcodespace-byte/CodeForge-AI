
import pytest
from fastapi.testclient import TestClient
import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATABASE_PATH", tmp_path / "test.db")
    monkeypatch.setattr(
        main,
        "SECRET_KEY",
        "test-secret-key-for-pytest-only-123456789"
    )

    with TestClient(main.app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers(client):
    client.post(
        "/api/auth/register",
        json={
            "email": "test@example.com",
            "password": "StrongPass123"
        }
    )

    response = client.post(
        "/api/auth/login",
        json={
            "email": "test@example.com",
            "password": "StrongPass123"
        }
    )

    token = response.json()["access_token"]

    return {"Authorization": f"Bearer {token}"}


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "operational"


def test_register(client):
    response = client.post(
        "/api/auth/register",
        json={
            "email": "test@example.com",
            "password": "StrongPass123"
        }
    )
    assert response.status_code == 201


def test_login(client):
    client.post(
        "/api/auth/register",
        json={
            "email": "test@example.com",
            "password": "StrongPass123"
        }
    )

    response = client.post(
        "/api/auth/login",
        json={
            "email": "test@example.com",
            "password": "StrongPass123"
        }
    )

    assert response.status_code == 200
    assert "access_token" in response.json()


def test_wrong_password(client):
    client.post(
        "/api/auth/register",
        json={
            "email": "test@example.com",
            "password": "StrongPass123"
        }
    )

    response = client.post(
        "/api/auth/login",
        json={
            "email": "test@example.com",
            "password": "WrongPass123"
        }
    )

    assert response.status_code == 401


def test_duplicate_email(client):
    payload = {
        "email": "test@example.com",
        "password": "StrongPass123"
    }

    client.post("/api/auth/register", json=payload)
    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 409


def test_profile_requires_login(client):
    response = client.get("/api/auth/me")
    assert response.status_code == 401


def test_profile_with_login(client, auth_headers):
    response = client.get(
        "/api/auth/me",
        headers=auth_headers
    )

    assert response.status_code == 200
    assert response.json()["user"]["email"] == "test@example.com"


def test_ai_assistant_requires_login(client):
    response = client.post(
        "/api/ai/assistant",
        json={"prompt": "Explain Python"}
    )

    assert response.status_code == 401


def test_analyzer_requires_login(client):
    response = client.post(
        "/api/analyze",
        json={"code": "print('Hello')"}
    )

    assert response.status_code == 401


def test_analyzer_valid_python(client, auth_headers):
    response = client.post(
        "/api/analyze",
        headers=auth_headers,
        json={
            "code": "def hello():\n    print('Hello')"
        }
    )

    assert response.status_code == 200
    assert response.json()["syntax_valid"] is True
    assert "hello" in response.json()["functions"]


def test_analyzer_invalid_python(client, auth_headers):
    response = client.post(
        "/api/analyze",
        headers=auth_headers,
        json={"code": "def hello("}
    )

    assert response.status_code == 200
    assert response.json()["syntax_valid"] is False


def test_bug_detector_requires_login(client):
    response = client.post(
        "/api/detect-bugs",
        json={"code": "print('Hello')"}
    )

    assert response.status_code == 401


def test_bug_detector_detects_eval(client, auth_headers):
    response = client.post(
        "/api/detect-bugs",
        headers=auth_headers,
        json={"code": "x = eval('2 + 2')"}
    )

    assert response.status_code == 200
    assert response.json()["issue_count"] >= 1


def test_bug_detector_detects_mutable_default(client, auth_headers):
    response = client.post(
        "/api/detect-bugs",
        headers=auth_headers,
        json={"code": "def add(item, items=[]):\n    items.append(item)"}
    )

    assert response.status_code == 200
    assert response.json()["issue_count"] >= 1


def test_history_requires_login(client):
    response = client.get("/api/history")
    assert response.status_code == 401


def test_history_records_analysis(client, auth_headers):
    client.post(
        "/api/analyze",
        headers=auth_headers,
        json={"code": "print('Hello')"}
    )

    response = client.get(
        "/api/history",
        headers=auth_headers
    )

    assert response.status_code == 200
    assert len(response.json()["history"]) >= 1
