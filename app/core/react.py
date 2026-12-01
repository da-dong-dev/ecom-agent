"""只读 ReAct harness（P5-9a）。

**只读**：工具来自 `app/tools/catalog.py`，只注册了查询类；模型看不到 `create_ticket` / `submit_refund`。
**4 步封顶**：最后一步不带工具，强制基于已有结果回答。
**不重试**：工具循环的下一步会自然纠偏；兜底路径上重试只会放大延迟。

固定管道（工具声明与执行在 `app/tools/registry.py`）：

    注册表 → 权限 → 丢弃 user_id / 未知参数 → 必填校验 → 字段归一
           → JSON Schema 校验 → asyncio.wait_for(timeout) → ToolResult
           → 结果截断 → span
"""
import json
import logging
from dataclasses import dataclass
from datetime import datetime

from app.core.llm import ToolChatReply, tool_chat
from app.core.prompts import PROMPT_GUARD
from app.core.tracer import record_span
from app.db.models import utcnow
from app.tools import catalog  # noqa: F401  导入即注册四个只读工具
from app.tools.registry import REGISTRY, execute_tool, model_tools

logger = logging.getLogger(__name__)

MAX_STEPS = 4
MAX_RESULT_CHARS = 2000
HISTORY_MESSAGES = 6

# 兼容旧入口：测试与文档仍按 react.TOOL_SPECS / react.TOOLS 取
TOOL_SPECS = REGISTRY
TOOL_WHITELIST: tuple[str, ...] = tuple(
    spec.name for spec in REGISTRY.values() if spec.permission == "read"
)
TOOLS = model_tools()

REACT_SYSTEM = """你是电商客服的兜底助手。你可以调用只读工具查真实数据，再回答用户。

规则：
1. 只读：不要尝试下单、退款、建单等写操作。
2. 工具能查到的，按工具结果回答；查不到就如实说，不要编造。
3. 最多 4 步；信息够了就回答，不要反复调工具。
4. search_kb 有证据才答，关键结论标 [1][2]；证据不足就说「暂时没有查到」。
5. 金额/价格看 `amount_text` / `price_text`，不要用分；不承诺时效、赔偿；不确定就引导人工。
6. 工具报错时，按错误说明修正参数或如实告知，不要换一个假答案。
"""


@dataclass(frozen=True)
class ReactResult:
    answer: str
    steps: int
    tool_calls: list[dict]
    citations: list[str]
    code: str                     # ok / step_limit / error


def _tool_content(payload: dict) -> str:
    text = json.dumps(payload, ensure_ascii=False, default=str)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + "…(截断)"
    return f"<tool_result>{text}</tool_result>"


def _assistant_message(reply: ToolChatReply) -> dict:
    message: dict = {"role": "assistant", "content": reply.content or ""}
    if reply.tool_calls:
        message["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": json.dumps(call.args, ensure_ascii=False),
                },
            }
            for call in reply.tool_calls
        ]
    return message


async def _span(
    trace_id: str | None,
    name: str,
    start: datetime,
    end: datetime,
    attrs: dict,
) -> None:
    if not trace_id:
        return
    await record_span(
        trace_id=trace_id, name=name, start_at=start, end_at=end, attrs=attrs
    )


async def _finish(
    result: ReactResult,
    *,
    trace_id: str | None,
    started: datetime,
) -> ReactResult:
    await _span(
        trace_id,
        "react:total",
        started,
        utcnow(),
        {
            "steps": result.steps,
            "code": result.code,
            "tool_calls": len(result.tool_calls),
            "citations": len(result.citations),
        },
    )
    return result


async def run(
    query: str,
    *,
    history: list[dict] | None = None,
    user_id: str,
    trace_id: str | None = None,
) -> ReactResult:
    """跑一次只读 ReAct，最多 `MAX_STEPS` 步。"""
    started = utcnow()
    messages: list[dict] = [
        {"role": "system", "content": REACT_SYSTEM + PROMPT_GUARD}
    ]
    for item in (history or [])[-HISTORY_MESSAGES:]:
        role = item.get("role")
        content = (item.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": query})

    tool_calls_log: list[dict] = []
    citations: list[str] = []

    for step in range(1, MAX_STEPS + 1):
        forced = step == MAX_STEPS
        step_started = utcnow()
        try:
            reply = await tool_chat(messages, [] if forced else TOOLS)
        except Exception:
            logger.warning("ReAct 模型调用失败", exc_info=True)
            return await _finish(
                ReactResult("", step, tool_calls_log, citations, "error"),
                trace_id=trace_id,
                started=started,
            )

        if not reply.tool_calls:
            answer = (reply.content or "").strip()
            await _span(
                trace_id,
                f"react:step:{step}",
                step_started,
                utcnow(),
                {"tools": [], "codes": [], "forced": forced},
            )
            code = "step_limit" if forced else ("ok" if answer else "error")
            return await _finish(
                ReactResult(answer, step, tool_calls_log, citations, code),
                trace_id=trace_id,
                started=started,
            )

        message = _assistant_message(reply)
        messages.append(message)
        codes: list[str] = []
        for call in reply.tool_calls:
            result = await execute_tool(call.name, call.args, user_id=user_id)
            code = result.get("code") or "ok"
            codes.append(code)
            tool_calls_log.append({"name": call.name, "code": code})
            if call.name == "search_kb":
                for hit in (result.get("data") or {}).get("hits") or []:
                    cid = hit.get("id")
                    if cid and cid not in citations:
                        citations.append(cid)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": _tool_content(result),
                }
            )

        await _span(
            trace_id,
            f"react:step:{step}",
            step_started,
            utcnow(),
            {
                "tools": [call.name for call in reply.tool_calls],
                "codes": codes,
                "forced": forced,
            },
        )

        if forced:
            # 正常不会走到：最后一步没有给工具。真出现 tool_calls 就到此为止
            return await _finish(
                ReactResult("", step, tool_calls_log, citations, "step_limit"),
                trace_id=trace_id,
                started=started,
            )

    # 理论到不了：循环最多 MAX_STEPS 次
    return await _finish(
        ReactResult("", MAX_STEPS, tool_calls_log, citations, "step_limit"),
        trace_id=trace_id,
        started=started,
    )
