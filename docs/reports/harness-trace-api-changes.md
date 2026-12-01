# Harness 增强 · Trace 查询接口与页面

> 日期：2026-12-02　分支：`feat/harness-tools-trace`
> 前置：[工具注册中心](./harness-tool-registry-changes.md)

---

## 1. 为什么做

`trace_span` 早就落库了，但没有查询入口：排查「这轮为什么慢/为什么走了兜底」
只能翻日志，或者直接连库写 SQL。这一项把 span 变成一个能看的页面。

## 2. 后端

| 文件 | 变化 |
|---|---|
| `app/core/trace_query.py` | 新增。`get_trace()` 还原单次调用链；`recent_traces()` 按 trace 分组出最近请求摘要 |
| `app/api/traces.py` | 新增。`GET /api/traces/recent`、`GET /api/traces/{trace_id}` |
| `app/config.py` | 新增 `enable_trace_api`，默认 `false` |
| `app/main.py` | 注册 traces 路由 |

设计点：

- **默认关闭**：`ENABLE_TRACE_API=false` 时两个接口都 404，和 `/api/eval/*`、`/api/review/*` 一致；
- **状态判定**：任一 span 未结束、`attrs.code` 是失败码（`timeout` / `internal` / `forbidden` 等）、
  或带 `error` 字段 → `error`；耗时 ≥ `slow_ms`（默认 3000ms）→ `slow`；否则 `ok`；
- **分组在内存做**：SQLite 下按 trace 聚合要窗口函数，排障页不值得。
  先取最近最多 2000 行 span，按 `trace_id` 分组，按开始时间倒序截断；
- **脱敏在返回前**：
  - 丢弃 `user_id` / `conversation_id` / 消息 id / `request_id`；
  - `order_id`、`tracking_no` 只留后四位；
  - 超过 50 字的字符串截断，列表最多 10 项。

## 3. 前端

| 文件 | 变化 |
|---|---|
| `client/src/lib/trace-api.ts` | 新增。`listRecentTraces()` / `getTrace()` |
| `client/src/pages/TracePage.tsx` | 新增。左侧最近请求 + 状态筛选，右侧 Timeline |
| `client/src/main.tsx` | `#/traces` 渲染 TracePage；仍不引入 router |
| `client/src/lib/trace-api.test.ts` | 新增 3 条：参数拼接、无参数、trace_id 编码 |

访问方式：`https://<域名>/#/traces`，也可以直接带 `?trace_id=xxx`。
入口不在聊天页露出来，只在知道 hash 时进入；接口关着时页面会提示查不到。

## 4. 验证

- 后端 `1181 passed, 9 skipped`；
- 前端 `95 passed`（新增 3 条）；
- `npm run typecheck` 通过；
- `ruff` 仅剩既有 `SIM103`；
- 单测覆盖：排序与耗时、未结束 span、失败码、慢请求、脱敏、开关 404、参数透传。

## 5. 部署注意

默认 `ENABLE_TRACE_API=false`。演示前在 `.env` 里打开：

```
ENABLE_TRACE_API=true
```

打开后 `curl -H "X-Trace-Id: demo" ...` 发一轮对话，再从响应头拿到 trace_id，
访问 `/#/traces?trace_id=<id>` 即可回放。
