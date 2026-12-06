# Ch10 Plan：写操作闭环

> 对应 spec：`docs/superpowers/specs/ch10-write-actions-design.md`

## Phase 1：create_ticket

### Task 1：确认令牌

**文件**：`app/config.py`、`.env.example`、新增 `app/core/confirm.py`

- [x] `confirm_token_secret`（env，默认开发值）；
- [x] `sign_action(payload, ttl=600)`：payload + exp + rid → HMAC-SHA256；
- [x] `verify_action(token)`：验签、过期、返回 payload 或 None；
- [x] 测试：正常、篡改、过期、错误 secret。

### Task 2：工单仓储

**文件**：新增 `app/db/repo_ticket.py`

- [x] `create_ticket_idempotent(*, conversation_id, user_id, ticket_type, description, order_id, request_id, session=None)`：
  - 校验 conversation 属于 user（软删/不存在 → NotFound）；
  - 按 request_id 查已有工单 → 直接返回 `(ticket, True)`；
  - 不存在则 insert → `(ticket, False)`；
- [x] 测试：首次创建、重复 request_id、跨用户、会话不存在。

### Task 3：D 出口生成动作

**文件**：`app/graph/nodes.py`

- [x] `human_exit`：从 `raw_query` 抽订单号，生成 `confirm_ticket` 动作（token + preview）；
- [x] 保留 `transfer_human` 动作；
- [x] 直接「转人工」短路不建工单（没有确认动作时维持原行为）；
- [x] 测试：投诉回答带 confirm_ticket，preview 字段正确。

### Task 4：确认执行

**文件**：`app/api/chat.py`

- [x] `selected_action.type == "confirm_ticket"` 时短路（在 transfer 短路之后）：
  - 验签；校验 `uid`/`cid`；
  - 调 `create_ticket_idempotent`；
  - 回答成功/重复/过期三种；过期但签名有效时重新发卡（不执行）；
  - 记录 trace `action:confirm`；
- [x] 保存 user/assistant 消息，复用 `_finalize_answer`；
- [x] 测试：成功、重复、过期、篡改、跨用户。

### Task 5：前端

**文件**：`client/src/components/ActionBar.tsx`、`client/src/lib/actionLabel.ts`、测试

- [x] `confirm_ticket` 渲染「创建工单」按钮（带类型/订单预览）；
- [x] `actionLabel` 返回「创建工单」；
- [x] 测试：点击发出 selected_action。

### Task 6：文档与验收

- [x] README/交接文档补写操作；
- [ ] 手工验收：投诉 → 创建工单 → 重复点击 → 工单号一致（部署后做）；
- [x] 全量测试。

## Phase 2：submit_refund（已实现）

- [x] rules 出口生成 `confirm_refund`（可退 + 金额 > 0）；
- [x] 令牌绑定订单/金额/原因/request_id；
- [x] `repo_refund.execute_refund`：归属/状态/金额校验 + 条件更新订单为「退款中」；
- [x] 同一事务建退款工单，request_id 幂等；
- [x] 前端「确认退款」卡片；
- [x] 后端 1210 passed，前端 97 passed；
- [x] 线上验证：工单、过期重发、退款确认、订单状态/工单落库；
- [x] 公共 demo：访客首次聊天自动 seed 两笔演示订单（幂等）；
- [ ] 评测回归（后续）。

## 工期

| 阶段 | 工期 |
|---|---|
| Phase 1 | 约 1 天 |
| Phase 2 | 约 0.5–1 天 |
