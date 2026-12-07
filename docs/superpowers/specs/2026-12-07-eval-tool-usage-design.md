# 评测接口：工具调用 + 请求级 Token

> 2026-12-07。配合 EvalFlow `2026-12-07-tool-token-eval-design.md`。

## 目标

`POST /api/eval/chat` 在现有 answer / references / hits / signals 之外，返回：

- 本轮实际执行的工具：`[{"name": "query_order", "code": "ok"}]`；
- 本轮 LLM token：`{"prompt_tokens": 123, "completion_tokens": 45}`。

EvalFlow 用它计算工具选择正确率，并区分「EvalFlow 自己烧的 token」与「被测系统烧的 token」。

## 数据来源

- 工具：本轮 `trace_span` 中 `tool:<name>` 的行；
  - 工具注册中心/ReAct 已有；
  - `data_exit` 的直接查询（query_order / query_logistics / query_stock）补同样命名的 span。
- token：`core/limits.py` 的请求级收集器，由 `core/llm.py` 每次调用后更新。

## 兼容性

- 评测接口仍受 `ENABLE_EVAL_API` 控制；
- 产品聊天接口不变；
- 不记录工具参数值，只记录工具名与结果码，避免订单号等进评测数据。
