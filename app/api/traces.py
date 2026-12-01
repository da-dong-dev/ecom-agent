"""Trace 查询 API（内部排障）。

默认关闭：`ENABLE_TRACE_API=false` 时所有接口 404，和 `/api/eval/*`、`/api/review/*` 一致。
attrs 在返回前脱敏（丢身份字段、掩单号、截断长文本）。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/traces/recent` | 最近请求摘要，支持 `status=error/slow/ok` |
| GET | `/api/traces/{trace_id}` | 一次请求的完整 span 列表 |
"""
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.trace_query import get_trace, recent_traces
from app.db.session import get_session

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def _require_enabled() -> None:
    if not get_settings().enable_trace_api:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(dependencies=[Depends(_require_enabled)])


@router.get("/api/traces/recent")
async def traces_recent(
    session: SessionDep,
    limit: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None, pattern="^(error|slow|ok)$"),
    slow_ms: int = Query(default=3000, ge=0, le=60000),
) -> dict[str, Any]:
    items = await recent_traces(
        limit=limit, status=status, slow_ms=slow_ms, session=session
    )
    return {"items": items}


@router.get("/api/traces/{trace_id}")
async def traces_detail(trace_id: str, session: SessionDep) -> dict[str, Any]:
    trace = await get_trace(trace_id, session=session)
    if trace is None:
        raise HTTPException(status_code=404, detail="Not Found")
    return trace
