"""工具注册中心：声明、校验、执行分开。

**为什么单独抽出来**：ReAct 之外还有规则出口，工具定义不能绑在某一个 agent 上。
这里只放通用能力，具体工具在 `app/tools/catalog.py`，导入即注册。

固定管道（`execute_tool`）：

    注册表 -> 权限 -> 丢弃未声明参数 -> 必填校验 -> 字段归一
           -> JSON Schema 校验 -> asyncio.wait_for(timeout) -> ToolResult
           -> 结果截断由调用方做 -> span

约定：

- **模型只看到只读工具**：`permission="write"` 的工具注册了也不下发；
- **归一在校验之前**：模型常把数字写成字符串，先把可救的救回来，再按 schema 卡；
- **never-raises**：所有错误转成 `{"code": ...}` 回灌模型，不打断这一轮对话。
"""
import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from app.core.logging import trace_id_var
from app.core.tracer import record_span
from app.db.models import utcnow
from app.tools.orders import ToolResult

logger = logging.getLogger(__name__)

Permission = Literal["read", "write"]

ToolHandler = Callable[[dict, str], Awaitable[ToolResult | dict]]


@dataclass(frozen=True)
class ToolSpec:
    """一个工具的完整声明。

    `str_fields` / `upper_fields` / `int_fields` 是字段级归一规则：
    统一在这里描述，执行器里不写 per-tool 的 if/elif。
    """

    name: str
    description: str
    parameters: dict
    required: tuple[str, ...]
    handler: ToolHandler
    timeout: float = 5.0
    permission: Permission = "read"
    source: str = "builtin"          # 来源：builtin / mcp:<name>
    version: int = 1
    str_fields: tuple[str, ...] = ()
    upper_fields: tuple[str, ...] = ()
    # 字段 -> (默认值, 最小值, 最大值)
    int_fields: dict[str, tuple[int, int, int]] = field(default_factory=dict)


REGISTRY: dict[str, ToolSpec] = {}
_VALIDATORS: dict[str, Draft202012Validator] = {}


def build_spec(
    name: str,
    description: str,
    properties: dict,
    required: tuple[str, ...],
    handler: ToolHandler,
    *,
    timeout: float = 5.0,
    permission: Permission = "read",
    source: str = "builtin",
    version: int = 1,
    str_fields: tuple[str, ...] = (),
    upper_fields: tuple[str, ...] = (),
    int_fields: dict[str, tuple[int, int, int]] | None = None,
) -> ToolSpec:
    """拼出 JSON Schema 形状的 `ToolSpec`；只构造，不注册。"""
    return ToolSpec(
        name=name,
        description=description,
        parameters={
            "type": "object",
            "properties": properties,
            "required": list(required),
        },
        required=required,
        handler=handler,
        timeout=timeout,
        permission=permission,
        source=source,
        version=version,
        str_fields=str_fields,
        upper_fields=upper_fields,
        int_fields=int_fields or {},
    )


def register(spec: ToolSpec) -> ToolSpec:
    """注册一个工具；重名直接报错，避免 import 顺序悄悄覆盖。"""
    if spec.name in REGISTRY:
        raise ValueError(f"工具重复注册：{spec.name}")
    REGISTRY[spec.name] = spec
    _VALIDATORS[spec.name] = Draft202012Validator(spec.parameters)
    return spec


def get(name: str) -> ToolSpec | None:
    return REGISTRY.get(name)


def model_tools() -> list[dict]:
    """下发给模型的工具列表：只读子集，写工具永远不出现。"""
    return [
        {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.parameters,
            },
        }
        for spec in REGISTRY.values()
        if spec.permission == "read"
    ]


def normalize_args(spec: ToolSpec, args: dict) -> dict:
    """按字段元数据做统一归一：转字符串、转大写、整数夹到区间。"""
    for key in spec.str_fields:
        if args.get(key) is not None:
            args[key] = str(args[key])
    for key in spec.upper_fields:
        if args.get(key) is not None:
            args[key] = str(args[key]).upper()
    for key, (default, low, high) in spec.int_fields.items():
        try:
            value = int(args.get(key, default))
        except (TypeError, ValueError):
            value = default
        args[key] = max(low, min(value, high))
    return args


def _describe(error: ValidationError) -> str:
    """把 jsonschema 的英文报错翻成一句能回灌模型的话。"""
    path = ".".join(str(part) for part in error.absolute_path) or "参数"
    if error.validator == "required":
        return f"缺少参数：{path}"
    if error.validator == "type":
        return f"{path} 类型应为 {error.validator_value}"
    if error.validator == "enum":
        allowed = "、".join(str(item) for item in error.validator_value)
        return f"{path} 只能是：{allowed}"
    if error.validator == "minimum":
        return f"{path} 不能小于 {error.validator_value}"
    if error.validator == "maximum":
        return f"{path} 不能大于 {error.validator_value}"
    if error.validator == "minLength":
        return f"{path} 太短"
    return f"{path} 不合法"


def validate_args(name: str, args: dict) -> str | None:
    """schema 校验；合法返回 None，不合法返回给模型看的原因。"""
    validator = _VALIDATORS.get(name)
    if validator is None:
        return None
    errors = sorted(validator.iter_errors(args), key=lambda item: list(item.absolute_path))
    if not errors:
        return None
    return _describe(errors[0])


def _normalize_result(result: ToolResult | dict) -> dict:
    if isinstance(result, ToolResult):
        payload: dict = {"code": result.code or "ok"}
        if result.data is not None:
            payload["data"] = result.data
        return payload
    return result


async def _span(spec: ToolSpec, code: str, started: datetime, arg_keys: list[str]) -> None:
    """工具级 span：只记参数名不记值，避免订单号、手机号进 trace。"""
    trace_id = trace_id_var.get()
    if not trace_id or trace_id == "-":
        return
    await record_span(
        trace_id=trace_id,
        name=f"tool:{spec.name}",
        start_at=started,
        end_at=utcnow(),
        attrs={
            "tool": spec.name,
            "source": spec.source,
            "version": spec.version,
            "code": code,
            "arg_keys": arg_keys,
        },
    )


async def execute_tool(
    name: str,
    args: dict,
    *,
    user_id: str,
    allow_write: bool = False,
) -> dict:
    """执行一个工具调用；never-raises，错误转成 `{"code": ...}` 回灌。"""
    spec = get(name)
    if spec is None:
        return {"code": "unknown_tool", "message": f"未知工具 {name}"}
    if spec.permission == "write" and not allow_write:
        return {"code": "forbidden", "message": f"工具 {name} 需要写权限，当前入口只读"}

    # 只保留 schema 里声明的参数：模型传的 user_id / conversation_id 一律丢弃，
    # 身份由调用方在校验之后注入，模型不能自己改。
    cleaned = {
        key: value
        for key, value in (args or {}).items()
        if key in spec.parameters["properties"]
    }
    missing = [key for key in spec.required if not cleaned.get(key)]
    if missing:
        return {"code": "invalid_arg", "message": f"缺少参数：{', '.join(missing)}"}

    cleaned = normalize_args(spec, cleaned)
    problem = validate_args(name, cleaned)
    if problem:
        return {"code": "invalid_arg", "message": problem}

    started = utcnow()
    code = "ok"
    try:
        result = await asyncio.wait_for(
            spec.handler(cleaned, user_id), timeout=spec.timeout
        )
    except TimeoutError:
        code = "timeout"
        payload = {"code": code, "message": "工具执行超时"}
    except Exception:
        logger.warning("工具执行失败 name=%s", name, exc_info=True)
        code = "internal"
        payload = {"code": code, "message": "工具暂时不可用"}
    else:
        payload = _normalize_result(result)
        code = payload.get("code") or "ok"

    await _span(spec, code, started, sorted(cleaned))
    return payload
