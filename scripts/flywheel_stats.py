"""E2 飞轮运营统计（只读）。

用法：
    uv run python scripts/flywheel_stats.py
    uv run python scripts/flywheel_stats.py --json

直接读当前 `DATABASE_URL` 指向的 SQLite；不新增公网接口。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.core.kb_version import current_kb_version
from app.db.models import Faq, LowConfQuestion
from app.db.session import async_session


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


async def collect_stats(session: AsyncSession | None = None) -> dict[str, Any]:
    """返回飞轮队列、FAQ 与知识库版本。"""
    own = session is None
    s = session if session is not None else async_session()
    try:
        rows = (
            await s.execute(
                select(LowConfQuestion.status, func.count())
                .group_by(LowConfQuestion.status)
            )
        ).all()
        status_counts = {str(status): int(count) for status, count in rows}

        pending_raw = await s.scalar(
            select(func.count()).select_from(LowConfQuestion).where(
                LowConfQuestion.status == "pending",
                LowConfQuestion.normalized.is_(None),
            )
        )
        pending_canonical = await s.scalar(
            select(func.count()).select_from(LowConfQuestion).where(
                LowConfQuestion.status == "pending",
                LowConfQuestion.normalized.is_not(None),
                LowConfQuestion.merged_into.is_(None),
            )
        )
        faq_total = await s.scalar(
            select(func.count()).select_from(Faq).where(
                Faq.reviewed_at.is_not(None)
            )
        )
        faq_pending = await s.scalar(
            select(func.count()).select_from(Faq).where(
                Faq.reviewed_at.is_not(None),
                Faq.sync_status == "pending",
            )
        )
        last_reviewed = await s.scalar(
            select(func.max(LowConfQuestion.reviewed_at))
        )
        return {
            "pending_raw": int(pending_raw or 0),
            "pending_canonical": int(pending_canonical or 0),
            "approved": status_counts.get("approved", 0),
            "written_back": status_counts.get("written_back", 0),
            "rejected": status_counts.get("rejected", 0),
            "merged": status_counts.get("merged", 0),
            "faq_total": int(faq_total or 0),
            "faq_pending": int(faq_pending or 0),
            "kb_version": await current_kb_version(session=s),
            "last_reviewed_at": _iso(last_reviewed),
        }
    finally:
        if own:
            await s.close()


def render_human(stats: dict[str, Any]) -> str:
    return "\n".join(f"{key}: {value}" for key, value in stats.items())


async def main(args: argparse.Namespace) -> int:
    stats = await collect_stats()
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2, default=str))
    else:
        print(render_human(stats))
    return 0


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="E2 飞轮运营统计")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    return parser.parse_args(argv)


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main(_parse_args())))
    except Exception as exc:  # noqa: BLE001 - CLI 边界统一转成可读错误
        print(f"[失败] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
