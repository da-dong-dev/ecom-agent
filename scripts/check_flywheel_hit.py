"""E2 写回后命中验证（只读，不写库）。

用法：
    uv run python scripts/check_flywheel_hit.py --question "支持以旧换新吗"
    uv run python scripts/check_flywheel_hit.py --json \
      --question "支持以旧换新吗" --question "可以指定顺丰吗"

默认调本机 `/api/eval/chat`（需要 ENABLE_EVAL_API=true）。
脚本输出 FAQ 引用/命中情况，用来证明写回后的 FAQ 真能被检索到。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_BASE_URL = "http://127.0.0.1:8091"


def summarize(question: str, data: dict[str, Any]) -> dict[str, Any]:
    """从 /api/eval/chat 响应里提取 FAQ 引用与命中。"""
    references = data.get("references") or []
    hits = data.get("hits") or []
    ref_ids = [
        str(item.get("id"))
        for item in references
        if isinstance(item, dict) and item.get("id")
    ]
    hit_ids = [
        str(item.get("id"))
        for item in hits
        if isinstance(item, dict) and item.get("id")
    ]
    faq_references = [cid for cid in ref_ids if cid.startswith("faq-")]
    faq_hits = [cid for cid in hit_ids if cid.startswith("faq-")]
    return {
        "question": question,
        "route": data.get("route"),
        "answer": data.get("answer"),
        "faq_references": faq_references,
        "faq_in_hits": faq_hits,
        "hit": bool(faq_references or faq_hits),
    }


def check_one(
    question: str,
    *,
    base_url: str = DEFAULT_BASE_URL,
    timeout: float = 120.0,
) -> dict[str, Any]:
    response = httpx.post(
        f"{base_url.rstrip('/')}/api/eval/chat",
        json={"message": question},
        timeout=timeout,
    )
    if response.status_code == 404:
        raise RuntimeError("接口 404：确认 ENABLE_EVAL_API=true，且没有被 Caddy 挡住")
    response.raise_for_status()
    return summarize(question, response.json())


def main(args: argparse.Namespace) -> int:
    results = [
        check_one(q, base_url=args.base_url, timeout=args.timeout)
        for q in args.question
    ]
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2, default=str))
    else:
        for item in results:
            print(f"问题：{item['question']}")
            print(f"  route：{item['route']}")
            print(f"  FAQ 引用：{item['faq_references'] or '—'}")
            print(f"  FAQ 召回：{item['faq_in_hits'] or '—'}")
            print(f"  命中：{'是' if item['hit'] else '否'}")
    return 0 if all(item["hit"] for item in results) else 1


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="E2 飞轮命中验证")
    parser.add_argument(
        "--question",
        action="append",
        required=True,
        help="要验证的问题，可重复传多次",
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--json", action="store_true")
    return parser.parse_args(argv)


if __name__ == "__main__":
    try:
        raise SystemExit(main(_parse_args()))
    except Exception as exc:  # noqa: BLE001 - CLI 边界统一转成可读错误
        print(f"[失败] {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
