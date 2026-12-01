"""Trace API：开关、404、参数透传。

查询与脱敏逻辑由 `tests/core/test_trace_query.py` 覆盖；这里只验证 HTTP 接线。
"""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api import traces as traces_api
from app.db.session import get_session


@pytest.fixture
def client():
    from app.main import app

    async def fake_session():
        yield None

    app.dependency_overrides[get_session] = fake_session
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(
        traces_api, "get_settings", lambda: SimpleNamespace(enable_trace_api=True)
    )


def test_disabled_returns_404(client, monkeypatch):
    monkeypatch.setattr(
        traces_api, "get_settings", lambda: SimpleNamespace(enable_trace_api=False)
    )

    assert client.get("/api/traces/recent").status_code == 404
    assert client.get("/api/traces/t1").status_code == 404


def test_recent_passes_filters(client, enabled, monkeypatch):
    seen: dict = {}

    async def fake_recent(*, limit, status, slow_ms, session=None):
        seen.update({"limit": limit, "status": status, "slow_ms": slow_ms})
        return [{"trace_id": "t1", "status": "error"}]

    monkeypatch.setattr(traces_api, "recent_traces", fake_recent)

    resp = client.get("/api/traces/recent?limit=5&status=error&slow_ms=1000")

    assert resp.status_code == 200
    assert resp.json() == {"items": [{"trace_id": "t1", "status": "error"}]}
    assert seen == {"limit": 5, "status": "error", "slow_ms": 1000}


def test_recent_rejects_bad_status(client, enabled):
    assert client.get("/api/traces/recent?status=bogus").status_code == 422


def test_detail_returns_trace(client, enabled, monkeypatch):
    async def fake_trace(trace_id, *, session=None):
        assert trace_id == "t1"
        return {"trace_id": "t1", "spans": []}

    monkeypatch.setattr(traces_api, "get_trace", fake_trace)

    resp = client.get("/api/traces/t1")

    assert resp.status_code == 200
    assert resp.json() == {"trace_id": "t1", "spans": []}


def test_detail_missing_returns_404(client, enabled, monkeypatch):
    async def fake_trace(trace_id, *, session=None):
        return None

    monkeypatch.setattr(traces_api, "get_trace", fake_trace)

    assert client.get("/api/traces/nope").status_code == 404
