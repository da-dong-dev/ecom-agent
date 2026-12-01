"""Trace 查询：调用链还原、状态判定、脱敏。"""
import json
from datetime import datetime, timedelta

from app.core.trace_query import get_trace, recent_traces
from app.db.models import TraceSpan

START = datetime(2026, 12, 2, 10, 0, 0)


def _span(
    trace_id: str,
    name: str,
    *,
    span_id: str | None = None,
    offset_ms: int = 0,
    duration_ms: int = 100,
    attrs: dict | None = None,
    unfinished: bool = False,
) -> TraceSpan:
    start = START + timedelta(milliseconds=offset_ms)
    end = None if unfinished else start + timedelta(milliseconds=duration_ms)
    return TraceSpan(
        trace_id=trace_id,
        span_id=span_id or f"{trace_id}-{name}",
        name=name,
        start_at=start,
        end_at=end,
        attrs=None if attrs is None else json.dumps(attrs, ensure_ascii=False),
    )


async def test_get_trace_restores_order_and_duration(session):
    session.add_all(
        [
            _span("t1", "turn:total", offset_ms=500, duration_ms=100, attrs={"route": "B"}),
            _span("t1", "node:classify_intent", offset_ms=0, duration_ms=500),
            _span("t1", "tool:query_order", offset_ms=100, duration_ms=50, attrs={"code": "ok"}),
        ]
    )
    await session.commit()

    trace = await get_trace("t1", session=session)

    assert trace is not None
    assert [span["name"] for span in trace["spans"]] == [
        "node:classify_intent",
        "tool:query_order",
        "turn:total",
    ]
    assert trace["duration_ms"] == 600
    assert trace["route"] == "B"
    assert trace["status"] == "ok"


async def test_get_trace_missing_returns_none(session):
    assert await get_trace("nope", session=session) is None


async def test_attrs_are_scrubbed(session):
    session.add(
        _span(
            "t1",
            "turn:persist",
            attrs={
                "user_id": "u1",
                "conversation_id": 7,
                "client_message_id": "abc-123",
                "order_id": "123456789",
                "note": "x" * 80,
                "keys": ["a", "b"],
            },
        )
    )
    await session.commit()

    trace = await get_trace("t1", session=session)
    attrs = trace["spans"][0]["attrs"]

    assert "user_id" not in attrs
    assert "conversation_id" not in attrs
    assert "client_message_id" not in attrs
    assert attrs["order_id"] == "…6789"
    assert attrs["note"].endswith("…") and len(attrs["note"]) == 51
    assert attrs["keys"] == ["a", "b"]


async def test_error_span_marks_trace(session):
    session.add_all(
        [
            _span("t1", "turn:total", duration_ms=10),
            _span("t1", "tool:query_order", offset_ms=20, attrs={"code": "timeout"}),
        ]
    )
    await session.commit()

    trace = await get_trace("t1", session=session)

    assert trace["status"] == "error"


async def test_unfinished_span_marks_trace(session):
    session.add(_span("t1", "node:generate", unfinished=True))
    await session.commit()

    trace = await get_trace("t1", session=session)

    assert trace["status"] == "error"
    assert trace["spans"][0]["end_at"] is None
    assert trace["spans"][0]["duration_ms"] is None


async def test_recent_groups_by_trace_and_filters(session):
    session.add_all(
        [
            _span("ok-1", "turn:total", offset_ms=0, duration_ms=100),
            _span("err-1", "turn:total", offset_ms=1000, duration_ms=100),
            _span("err-1", "tool:query_stock", offset_ms=1010, attrs={"code": "internal"}),
            _span("slow-1", "turn:total", offset_ms=2000, duration_ms=4000),
        ]
    )
    await session.commit()

    all_items = await recent_traces(session=session)
    assert {item["trace_id"]: item["status"] for item in all_items} == {
        "ok-1": "ok",
        "err-1": "error",
        "slow-1": "slow",
    }
    # 倒序：最近开始的在前
    assert all_items[0]["trace_id"] == "slow-1"

    errors = await recent_traces(status="error", session=session)
    assert [item["trace_id"] for item in errors] == ["err-1"]

    slow = await recent_traces(status="slow", slow_ms=3000, session=session)
    assert [item["trace_id"] for item in slow] == ["slow-1"]
