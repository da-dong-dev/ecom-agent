"""E2 运营脚本：统计口径与命中判定。"""
from datetime import datetime

import pytest

from app.db.models import Faq, LowConfQuestion
from scripts.check_flywheel_hit import summarize
from scripts.flywheel_stats import collect_stats


@pytest.mark.asyncio
async def test_collect_stats_counts_queue_and_faq(session, monkeypatch):
    async def fake_version(*, session=None):
        return "test-kb"

    monkeypatch.setattr("scripts.flywheel_stats.current_kb_version", fake_version)

    session.add_all(
        [
            LowConfQuestion(question="原始1", status="pending"),
            LowConfQuestion(question="原始2", status="pending", normalized="标准2"),
            LowConfQuestion(question="原始3", status="merged", normalized="标准3", merged_into=2),
            LowConfQuestion(question="原始4", status="approved", normalized="标准4"),
            LowConfQuestion(question="原始5", status="written_back", normalized="标准5"),
            LowConfQuestion(question="原始6", status="rejected", normalized="标准6"),
            Faq(
                question="标准5",
                answer="答案",
                source_type="flywheel",
                source_question_id=5,
                reviewed_at=datetime(2026, 12, 7, 10, 0, 0),
                sync_status="synced",
            ),
        ]
    )
    await session.commit()

    stats = await collect_stats(session=session)

    assert stats["pending_raw"] == 1
    assert stats["pending_canonical"] == 1
    assert stats["merged"] == 1
    assert stats["approved"] == 1
    assert stats["written_back"] == 1
    assert stats["rejected"] == 1
    assert stats["faq_total"] == 1
    assert stats["faq_pending"] == 0
    assert stats["kb_version"] == "test-kb"
    assert stats["last_reviewed_at"] is None


def test_summarize_detects_faq_reference_and_recall():
    data = {
        "route": "knowledge",
        "answer": "支持以旧换新",
        "references": [{"id": "faq-7"}, {"id": "returns#x"}],
        "hits": [{"id": "faq-7"}, {"id": "returns#x"}],
    }
    result = summarize("支持以旧换新吗", data)

    assert result["hit"] is True
    assert result["faq_references"] == ["faq-7"]
    assert result["faq_in_hits"] == ["faq-7"]


def test_summarize_no_faq():
    result = summarize("普通问题", {"route": "knowledge", "references": [{"id": "doc#x"}]})
    assert result["hit"] is False
