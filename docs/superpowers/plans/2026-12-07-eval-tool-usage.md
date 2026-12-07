# 实施计划：评测接口（工具 + Token）

> 对应 spec：`docs/superpowers/specs/2026-12-07-eval-tool-usage-design.md`。

1. `core/limits.py`：请求级 `ContextVar`；`record_usage` 同步更新当前请求。
2. `core/llm.py`：已有调用点不用改，继续走 `record_usage`。
3. `api/eval.py`：
   - `begin_usage` / `end_usage` 包住 `run_turn`；
   - `_tool_calls(trace_id)` 从 trace `tool:` span 提取工具；
   - 响应追加 `tool_calls`、`usage`。
4. `graph/data_exit.py`：直接查询补 `tool:query_order` / `tool:query_logistics` / `tool:query_stock` span。
5. 测试：
   - `tests/test_limits.py`：请求级计量隔离；
   - `tests/api/test_eval_api.py`：响应字段；
   - 回归 `1218 passed, 9 skipped`。
