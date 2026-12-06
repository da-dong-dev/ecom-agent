# Ch10 设计：写操作闭环（确认 → 执行 → 幂等 → 审计）

> 2026-12-06。状态：Phase 1（create_ticket）与 Phase 2（submit_refund）均已实施（本地测试通过，待部署）。
> 上游：D10（写操作需确认）、D11（request_id 幂等）、D12（写操作不重试）。
> 范围：Phase 1 `create_ticket`（转人工/投诉建工单）；Phase 2 `submit_refund`（退款提交）。

---

## 1. 为什么做

- 当前只有只读工具；转人工只发话术 + `transfer_human` 动作，没有工单，客服接手后没有上下文；
- 退款链路停在「算出可退金额」，没有真正提交；
- 面试里「Agent 怎么安全执行写操作」目前只能讲设计。

## 2. 核心决策

| 问题 | 决策 | 理由 |
|---|---|---|
| 模型能否看到写工具 | **不能** | `model_tools()` 只下发只读；写工具不在 catalog |
| 写操作怎么触发 | 确定性出口生成动作 → 用户点击确认 → 执行 | 模型不参与写调用，避免幻觉 |
| 确认令牌 | **HMAC 签名令牌**，10 分钟过期，绑定 `user_id + conversation_id + action + payload + request_id` | 不需要额外的 pending 表；签名可验证、不可篡改 |
| 一次性 | 令牌内嵌固定 `request_id`；执行按 `request_id` 幂等 | 重复点击/网络重试只产生一次副作用 |
| 重试 | 写操作 **0 次重试** | 超时未必没执行，重复执行比失败更糟（D12） |
| 审计 | 工单落 `tickets` 表；令牌 payload 记录 conversation/order/type/description | 可回溯谁、何时、对哪单做了什么 |
| 归属校验 | 执行前校验令牌 `uid` == 当前用户、`cid` 属于该用户 | 防 token 盗用/换会话 |
| 失败语义 | 过期但签名有效 → 重新发卡；篡改/归属不符 → 明确提示重新发起；均不执行 | fail-closed |

## 3. Phase 1：create_ticket

### 流程

```
投诉意图 → human_exit
  → 生成 confirm_ticket 动作（token + preview）
  → 前端显示「创建工单」按钮
  → 用户点击 → 同一 /api/chat 流，selected_action={type: confirm_ticket, token}
  → 后端短路：验签 → 校验归属 → INSERT tickets(request_id) → 返回工单号
```

### 动作形状

```json
{
  "type": "confirm_ticket",
  "token": "<signed>",
  "preview": {"ticket_type": "投诉", "order_id": "1002", "description": "..."}
}
```

- 与 `transfer_human` 并存：用户可以直接转人工，也可以先建工单；
- 订单号从用户原话里抽取，抽不到允许为空（咨询类工单）；
- description 取用户原话前 200 字。

### 执行

- `tickets`：`conversation_id / order_id / ticket_type / description / request_id`；
- `request_id` 来自令牌，`uk_ticket_idem` 唯一索引兜底；
- 同一令牌重复点击 → 查到已有工单，返回同一工单号，标记 `duplicate=true`；
- 工单不存在用户表，归属通过 `conversations.user_id` 校验。

### 回答

- 成功：`已为您创建工单（投诉），人工客服会尽快跟进。`（不暴露内部自增 id）
- 重复：`该工单已经创建，无需重复提交。`
- 过期但签名有效：重新签发同一 `request_id` 的确认卡，提示再点一次；
- 篡改/跨用户/跨会话：`确认已过期或无效，请重新发起。`

## 4. Phase 2：submit_refund（已实施）

- `rules` 出口在「可退 + 金额 > 0」时生成 `confirm_refund` 动作；
- 令牌绑定 `order_id / amount / reason_code / item_count / request_id`；
- 确认执行（`app/db/repo_refund.py`）：
  - 先按 request_id 查工单 → 已存在直接返回 duplicate，不再动订单；
  - 查订单归属；状态必须是 `待发货 / 已发货 / 已签收`；
  - 金额必须 >0 且不超过订单实付；
  - 条件更新订单状态为 `退款中`（`WHERE status IN (...)`，并发下只有一个成功）；
  - 同一事务写 `tickets`（type=退款，request_id 复用）作为审计/客服队列；
- 金额仍由服务端纯函数算，令牌由服务端签名；执行前校验归属、状态和金额上限；
- 过期令牌重新发卡；篡改/跨用户拒绝。

## 5. 非目标

- 不接真实支付/退款网关（v1 用订单状态 + 工单模拟）；
- 不把 `submit_*` 注册成模型工具；
- 不做批次退款/自动审批；
- 不重试写操作。

## 6. 验收

| 项 | 标准 |
|---|---|
| 模型不可见写工具 | `model_tools()` 不含 `create_ticket` / `submit_refund` |
| 确认前无副作用 | 只发动作，不建工单 |
| 点击确认 | 建一张工单，返回工单号 |
| 重复点击 | 同一 `request_id` 只建一张，返回同一工单 |
| 篡改令牌 | 拒绝执行 |
| 过期令牌 | 不执行，重新签发确认卡；篡改令牌拒绝 |
| 跨用户令牌 | 拒绝执行 |
| trace | `action:confirm` span 记录 action/request_id/结果 |

## 7. 线上验证结果（2026-12-06）

环境：`feat/write-actions` 部署到服务器，`ENABLE_WRITE_ACTIONS=true`。

已验证：

| 场景 | 结果 |
|---|---|
| 投诉 → 创建工单 | 工单创建成功，回复不暴露内部自增 id |
| 重复确认 | `request_id` 幂等；UI 卡片一次性，双击/重试由后端兜底 |
| 过期确认卡 | 返回「已重新生成」，新卡确认成功 |
| 待发货订单退款 | 卡片金额 1249.00 元；确认后订单变「退款中」+ 退款工单 |
| trace | `action:confirm` 记录 `ok / duplicate / confirm_expired / wrong_status` 等 code |

已知非阻塞问题：

1. ✅ 已修复：公共 demo 访客首次聊天自动 seed 两笔演示订单（待发货 / 已签收），见 `app/services/demo_data.py`；
2. 待发货取消也统一置为「退款中」，严格业务可能应为「已关闭」；
3. 退款回答仍提示“在订单页申请取消”，与确认卡片重复，可优化话术；
4. 确认后 `signals.refund_eligible` 为 false，属于展示口径，不影响执行。
