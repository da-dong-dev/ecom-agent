"""Trace 查询：把 `trace_span` 行还原成一次请求的调用链。

两个入口：

- `get_trace(trace_id)`：一个请求的全部 span，按开始时间排序；
- `recent_traces(...)`：最近请求摘要，供排障页左侧列表。

**为什么在 Python 里分组而不是 SQL**：SQLite 下 `attrs` 是 JSON 文本，
按 trace_id 聚合耗时要窗口函数，本地排障没必要；一次取最近几千行、
在内存里分组就够了。数据量真上来再换 SQL 或时序库。

**脱敏是硬要求**：attrs 里有消息 id、订单号，接口默认关闭之外，
返回前还要丢掉身份字段、掩掉单号、截断长文本。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import TraceSpan
from app.db.session import session_scope

# 这些字段和排障无关，只会泄露身份/会话关系
_DROP_KEYS = {
    "user_id",
    "visitor_id",
    "conversation_id",
    "cid",
    "session_id",
    "request_id",
    "message_id",
    "client_message_id",
    "assistant_message_id",
}

# 单号只留后四位，够定位又不够枚举
_MASK_SUFFIXES = ("order_id", "tracking_no")

_MAX_TEXT = 50
_MAX_LIST = 10
# 一次请求的 span 没几行，50 倍余量足够覆盖 limit 个请求
_SPAN_SCAN_FACTOR = 50
_MAX_SCAN = 2000

# 这些工具码表示异常，排障页要能一眼看到
_FAIL_CODES = {
    "error",
    "timeout",
    "internal",
    "forbidden",
    "unknown_tool",
    "invalid_arg",
    "confirm_invalid",
    "confirm_expired",
    "wrong_status",
    "amount_mismatch",
    "not_found",
}


def _parse_attrs(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {"raw": raw[:_MAX_TEXT]}
    return data if isinstance(data, dict) else {"value": data}


def _mask(value: Any) -> Any:
    text = str(value)
    return text if len(text) <= 4 else f"…{text[-4:]}"


def _scrub(key: str, value: Any) -> Any:
    """按字段名决定丢弃、掩码还是截断；递归处理嵌套 dict / list。"""
    if isinstance(value, dict):
        return {
            child_key: _scrub(child_key, child_value)
            for child_key, child_value in value.items()
            if child_key not in _DROP_KEYS
        }
    if isinstance(value, list):
        return [_scrub(key, item) for item in value[:_MAX_LIST]]
    if isinstance(value, str):
        if key.endswith(_MASK_SUFFIXES):
            return _mask(value)
        if len(value) > _MAX_TEXT:
            return value[:_MAX_TEXT] + "…"
    return value


def _scrub_attrs(attrs: dict[str, Any]) -> dict[str, Any]:
    return {
        key: _scrub(key, value) for key, value in attrs.items() if key not in _DROP_KEYS
    }


def _duration_ms(start_at: datetime, end_at: datetime | None) -> int | None:
    if end_at is None:
        return None
    return max(0, round((end_at - start_at).total_seconds() * 1000))


def _span_dict(row: TraceSpan, attrs: dict[str, Any]) -> dict[str, Any]:
    return {
        "span_id": row.span_id,
        "parent_span_id": row.parent_span_id,
        "name": row.name,
        "start_at": row.start_at.isoformat(),
        "end_at": None if row.end_at is None else row.end_at.isoformat(),
        "duration_ms": _duration_ms(row.start_at, row.end_at),
        "attrs": _scrub_attrs(attrs),
    }


def _is_error(attrs: dict[str, Any]) -> bool:
    if attrs.get("error"):
        return True
    return attrs.get("code") in _FAIL_CODES


def _trace_status(parsed: list[tuple[TraceSpan, dict[str, Any]]], duration_ms: int, slow_ms: int) -> str:
    if any(row.end_at is None or _is_error(attrs) for row, attrs in parsed):
        return "error"
    if slow_ms > 0 and duration_ms >= slow_ms:
        return "slow"
    return "ok"


def _route(parsed: list[tuple[TraceSpan, dict[str, Any]]]) -> str | None:
    for row, attrs in parsed:
        if row.name == "turn:total":
            route = attrs.get("route")
            return route if isinstance(route, str) else None
    return None


def _summary(
    trace_id: str,
    rows: list[TraceSpan],
    slow_ms: int,
) -> dict[str, Any]:
    parsed = [(row, _parse_attrs(row.attrs)) for row in rows]
    started_at = min(row.start_at for row in rows)
    ended_at = max((row.end_at or row.start_at) for row in rows)
    duration_ms = _duration_ms(started_at, ended_at) or 0
    return {
        "trace_id": trace_id,
        "started_at": started_at.isoformat(),
        "duration_ms": duration_ms,
        "span_count": len(rows),
        "route": _route(parsed),
        "status": _trace_status(parsed, duration_ms, slow_ms),
    }


async def get_trace(
    trace_id: str, *, session: AsyncSession | None = None
) -> dict[str, Any] | None:
    """一个请求的完整调用链；查不到返回 None。"""
    stmt = (
        select(TraceSpan)
        .where(TraceSpan.trace_id == trace_id)
        .order_by(TraceSpan.start_at, TraceSpan.id)
    )
    async with session_scope(session) as s:
        rows = list((await s.execute(stmt)).scalars().all())
    if not rows:
        return None

    parsed = [(row, _parse_attrs(row.attrs)) for row in rows]
    started_at = min(row.start_at for row in rows)
    ended_at = max((row.end_at or row.start_at) for row in rows)
    duration_ms = _duration_ms(started_at, ended_at) or 0
    return {
        "trace_id": trace_id,
        "started_at": started_at.isoformat(),
        "duration_ms": duration_ms,
        "route": _route(parsed),
        "status": _trace_status(parsed, duration_ms, 0),
        "spans": [_span_dict(row, attrs) for row, attrs in parsed],
    }


async def recent_traces(
    *,
    limit: int = 20,
    status: str | None = None,
    slow_ms: int = 3000,
    session: AsyncSession | None = None,
) -> list[dict[str, Any]]:
    """最近请求摘要，按开始时间倒序。

    `status` 可选 `error` / `slow` / `ok`；不传则全部返回。
    先取最近若干 span 再按 trace 分组，避免为排障页写复杂的聚合 SQL。
    """
    limit = max(1, min(limit, 100))
    scan = min(max(limit * _SPAN_SCAN_FACTOR, 200), _MAX_SCAN)
    stmt = select(TraceSpan).order_by(TraceSpan.id.desc()).limit(scan)

    async with session_scope(session) as s:
        rows = list((await s.execute(stmt)).scalars().all())

    groups: dict[str, list[TraceSpan]] = {}
    for row in rows:
        groups.setdefault(row.trace_id, []).append(row)

    items = [_summary(trace_id, group, slow_ms) for trace_id, group in groups.items()]
    if status:
        items = [item for item in items if item["status"] == status]
    items.sort(key=lambda item: item["started_at"], reverse=True)
    return items[:limit]
