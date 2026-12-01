# Harness 增强 · 工具注册中心

> 日期：2026-12-02　分支：`feat/harness-tools-trace`
> 范围：把 `react.py` 里的工具声明与执行抽成独立注册中心，补权限与 schema 校验。
> 不改变四个只读工具的业务行为。

---

## 1. 为什么改

改之前，`ToolSpec`、`TOOL_SPECS`、`execute_tool` 都写在 `app/core/react.py`：

| 问题 | 后果 |
|---|---|
| 工具定义绑在 ReAct 上 | 规则出口想复用只能复制一份 |
| 校验只查「必填字段」 | 枚举、类型、数值范围写错也能进 handler |
| 权限靠约定 | 只要注册进来，模型就可能调用写工具 |
| 调用没有独立 span | 只能看到整个 ReAct 步，看不到单个工具耗时 |

## 2. 改了什么

| 文件 | 变化 |
|---|---|
| `app/tools/registry.py` | 新增。`ToolSpec`（含 `permission` / `source` / `version`）、`REGISTRY`、`register()` / `get()`、`model_tools()`、`normalize_args()`、`validate_args()`、`execute_tool()` |
| `app/tools/catalog.py` | 新增。四个只读工具的定义与 handler，导入即注册 |
| `app/core/react.py` | 只留 ReAct 循环；工具从 catalog / registry 取，`TOOL_SPECS` / `TOOL_WHITELIST` / `TOOLS` 保留为别名 |
| `tests/tools/test_registry.py` | 新增 10 条：写权限、类型错、枚举错、超时、异常、重复注册、span |
| `tests/core/test_react.py`、`tests/security/*` | 补丁目标从 `react.*` 改到 `catalog.*`，断言不变 |
| `pyproject.toml` / `uv.lock` | 新增 `jsonschema>=4.26.0` |

执行管道（`execute_tool`）：

```
注册表 → 权限 → 丢弃未声明参数 → 必填校验 → 字段归一
       → JSON Schema 校验 → asyncio.wait_for(timeout) → ToolResult
       → 失败转 {"code": ...} 回灌 → span
```

## 3. 两个关键取舍

**1）先归一，再校验。**
模型常把 `top_k` 写成 `"3"` 或 `99`。先按 `int_fields` 转成整数并夹到 `[1, 5]`，
再交给 schema，能救的救回来；归一后仍不合法才返回 `invalid_arg`。
如果把校验放前面，模型只是写法不标准就会被拒，多绕一轮。

**2）写工具注册但不认识。**
`ToolSpec.permission` 默认 `"read"`；`model_tools()` 只下发只读工具，
`execute_tool` 对写工具默认返回 `forbidden`，只有显式 `allow_write=True` 才执行。
这样以后接写操作（建单、退款），模型侧不会凭空多出能力。

## 4. 验证

- 全量：`1170 passed, 9 skipped`；
- 新增 10 条注册中心用例全过；
- `ruff check app tests` 仅剩 1 条既有 `SIM103`（`rules_exit.py`，本次未动）；
- 工具 span 只记参数名，不记订单号等业务值；没有 trace_id 时不写库。

## 5. 下一步

同一分支继续做 trace 查询接口 + `/traces` 页面：
用 `tool:*` 与 `react:step:*` 两类 span 还原一次请求的工具调用链。
