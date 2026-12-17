"""Task 1.1: GET / returns the placeholder page; 404-free static mount."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_index_serves_placeholder(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "placeholder" in r.text


def test_static_mount_exists(client):
    r = client.get("/static/index.html")
    assert r.status_code == 200
