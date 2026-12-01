"""工具注册中心：权限、schema 校验、执行器边界。

工具定义在 `app/tools/catalog.py`，这里用临时 spec 测通用能力，
不改动全局注册表（`monkeypatch.setitem` 结束后自动恢复）。
"""
import pytest
from jsonschema import Draft202012Validator


class _FakeTrace:
    def __init__(self, value: str) -> None:
        self._value = value

    def get(self) -> str:
        return self._value

from app.tools import registry
from app.tools.orders import ToolResult


async def _echo(args: dict, user_id: str) -> ToolResult:
    return ToolResult(True, None, {"ok": True, "user_id": user_id})


def _temp_spec(monkeypatch, name: str, **kwargs) -> registry.ToolSpec:
    spec = registry.build_spec(
        name,
        "测试用工具",
        kwargs.pop("properties", {"order_id": {"type": "string"}}),
        kwargs.pop("required", ("order_id",)),
        kwargs.pop("handler", _echo),
        **kwargs,
    )
    monkeypatch.setitem(registry.REGISTRY, name, spec)
    monkeypatch.setitem(registry._VALIDATORS, name, Draft202012Validator(spec.parameters))
    return spec


async def test_write_tool_is_rejected_by_default(monkeypatch):
    _temp_spec(monkeypatch, "__write__", permission="write")

    result = await registry.execute_tool("__write__", {"order_id": "1001"}, user_id="u1")

    assert result["code"] == "forbidden"


async def test_write_tool_runs_when_explicitly_allowed(monkeypatch):
    _temp_spec(monkeypatch, "__write__", permission="write")

    result = await registry.execute_tool(
        "__write__", {"order_id": "1001"}, user_id="u1", allow_write=True
    )

    assert result["code"] == "ok"
    assert result["data"]["user_id"] == "u1"


def test_model_tools_exclude_write(monkeypatch):
    _temp_spec(monkeypatch, "__write__", permission="write")

    names = {tool["function"]["name"] for tool in registry.model_tools()}

    assert "__write__" not in names


async def test_type_error_is_reported(monkeypatch):
    _temp_spec(
        monkeypatch,
        "__typed__",
        properties={"count": {"type": "integer"}},
        required=("count",),
    )

    result = await registry.execute_tool("__typed__", {"count": "abc"}, user_id="u1")

    assert result["code"] == "invalid_arg"
    assert "count" in result["message"]
    assert "integer" in result["message"]


async def test_enum_error_is_reported(monkeypatch):
    _temp_spec(
        monkeypatch,
        "__enum__",
        properties={"reason": {"type": "string", "enum": ["late", "damaged"]}},
        required=("reason",),
    )

    result = await registry.execute_tool("__enum__", {"reason": "其它"}, user_id="u1")

    assert result["code"] == "invalid_arg"
    assert "late" in result["message"] and "damaged" in result["message"]


async def test_handler_exception_is_internal(monkeypatch):
    async def boom(args: dict, user_id: str):
        raise RuntimeError("db down")

    _temp_spec(monkeypatch, "__boom__", handler=boom)

    result = await registry.execute_tool("__boom__", {"order_id": "1001"}, user_id="u1")

    assert result["code"] == "internal"
    assert "data" not in result


async def test_handler_timeout(monkeypatch):
    async def slow(args: dict, user_id: str):
        raise TimeoutError

    _temp_spec(monkeypatch, "__slow__", handler=slow, timeout=0.01)

    result = await registry.execute_tool("__slow__", {"order_id": "1001"}, user_id="u1")

    assert result["code"] == "timeout"


def test_duplicate_registration_is_rejected(monkeypatch):
    _temp_spec(monkeypatch, "__dup__")

    with pytest.raises(ValueError, match="重复注册"):
        registry.register(registry.get("__dup__"))


async def test_tool_call_records_span(monkeypatch):
    _temp_spec(monkeypatch, "__traced__")
    spans: list[dict] = []

    async def fake_span(**kwargs):
        spans.append(kwargs)

    monkeypatch.setattr(registry, "record_span", fake_span)
    monkeypatch.setattr(registry, "trace_id_var", _FakeTrace("trace-1"))

    await registry.execute_tool("__traced__", {"order_id": "1001"}, user_id="u1")

    assert spans[0]["trace_id"] == "trace-1"
    assert spans[0]["name"] == "tool:__traced__"
    assert spans[0]["attrs"]["code"] == "ok"
    # 只记参数名，不把订单号这类业务值写进 trace
    assert spans[0]["attrs"]["arg_keys"] == ["order_id"]
    assert "1001" not in str(spans[0]["attrs"])


async def test_no_span_without_trace_id(monkeypatch):
    _temp_spec(monkeypatch, "__untraced__")
    spans: list[dict] = []

    async def fake_span(**kwargs):
        spans.append(kwargs)

    monkeypatch.setattr(registry, "record_span", fake_span)

    await registry.execute_tool("__untraced__", {"order_id": "1001"}, user_id="u1")

    assert spans == []
