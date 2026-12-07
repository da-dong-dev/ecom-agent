"""`/api/eval/chat`：证据映射、开关与错误码。"""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import eval as eval_module
from app.api.chat import ChatError
from app.api.eval import EvalRequest, eval_chat


def _settings(enabled: bool = True):
    return SimpleNamespace(enable_eval_api=enabled)


async def test_disabled_returns_404(monkeypatch):
    monkeypatch.setattr(eval_module, "get_settings", lambda: _settings(False))

    with pytest.raises(HTTPException) as exc:
        await eval_chat(EvalRequest(message="你好"))

    assert exc.value.status_code == 404


async def test_maps_answer_evidence_and_signals(monkeypatch):
    async def fake_run(message, cid, trace, *, capture=None, **kwargs):
        capture.update(
            final={
                "route": "knowledge",
                "intent": "政策问答",
                "citation_ids": ["a"],
                "evidence": [
                    {"id": "a", "text": "证据 A", "source": "s", "rrf_score": 0.9},
                    {"id": "b", "text": "证据 B", "source": "s", "rrf_score": 0.8},
                ],
                "refund_judgement": {"eligible": True, "reason_code": "ok"},
                "refund_amount": 129900,
                "tool_code": "ok",
                "order_snapshot": {"secret": "不该外露"},
            },
            answer="答案 [1]",
            actions=[{"type": "transfer_human"}],
            violations=["amount"],
        )
        yield {"event": "ack", "conversation_id": 7}
        yield {"delta": "答案 [1]"}

    monkeypatch.setattr(eval_module, "run_turn", fake_run)
    monkeypatch.setattr(eval_module, "get_settings", lambda: _settings())

    data = await eval_chat(EvalRequest(message="退货政策是什么"))

    assert data["conversation_id"] == 7
    assert data["route"] == "knowledge"
    assert data["answer"] == "答案 [1]"
    assert [item["id"] for item in data["references"]] == ["a"]
    assert [item["rank"] for item in data["hits"]] == [1, 2]
    assert data["hits"][1]["cited"] is False
    assert data["actions"] == [{"type": "transfer_human"}]
    assert data["violations"] == ["amount"]
    assert data["signals"]["refund"]["amount"] == 129900
    assert "secret" not in str(data["signals"])


async def test_returns_tool_calls_and_per_request_usage(monkeypatch):
    async def fake_run(message, cid, trace, *, capture=None, **kwargs):
        from app.core import limits

        limits.record_usage(120, 30, price_input_per_1m=0, price_output_per_1m=0)
        capture.update(final={"route": "data", "answer": "ok"}, answer="ok")
        yield {"delta": "ok"}

    async def fake_tools(_trace_id):
        return [{"name": "query_order", "code": "ok"}]

    monkeypatch.setattr(eval_module, "run_turn", fake_run)
    monkeypatch.setattr(eval_module, "_tool_calls", fake_tools)
    monkeypatch.setattr(eval_module, "get_settings", lambda: _settings())

    data = await eval_chat(EvalRequest(message="查订单"))

    assert data["tool_calls"] == [{"name": "query_order", "code": "ok"}]
    assert data["usage"] == {"prompt_tokens": 120, "completion_tokens": 30}


async def test_tool_calls_only_extracts_tool_spans(monkeypatch):
    async def fake_get_trace(_trace_id):
        return {
            "spans": [
                {"name": "node:knowledge", "attrs": {}},
                {"name": "tool:search_kb", "attrs": {"code": "ok"}},
                {"name": "tool:query_order", "attrs": {"code": "ok"}},
            ]
        }

    monkeypatch.setattr(eval_module, "get_trace", fake_get_trace)
    assert await eval_module._tool_calls("t1") == [
        {"name": "search_kb", "code": "ok"},
        {"name": "query_order", "code": "ok"},
    ]


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("invalid_arg", 422),
        ("timeout", 504),
        ("not_found", 404),
        ("busy", 429),
        ("internal", 500),
    ],
)
async def test_chat_error_mapping(monkeypatch, code, status):
    async def boom(*args, **kwargs):
        if False:
            yield
        raise ChatError(code, "x")

    monkeypatch.setattr(eval_module, "run_turn", boom)
    monkeypatch.setattr(eval_module, "get_settings", lambda: _settings())

    with pytest.raises(HTTPException) as exc:
        await eval_chat(EvalRequest(message="你好"))

    assert exc.value.status_code == status


async def test_internal_error_500(monkeypatch):
    async def boom(*args, **kwargs):
        if False:
            yield
        raise RuntimeError("boom")

    monkeypatch.setattr(eval_module, "run_turn", boom)
    monkeypatch.setattr(eval_module, "get_settings", lambda: _settings())

    with pytest.raises(HTTPException) as exc:
        await eval_chat(EvalRequest(message="你好"))

    assert exc.value.status_code == 500
