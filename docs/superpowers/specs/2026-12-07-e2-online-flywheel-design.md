# E2 线上数据飞轮：低置信 → 审核 → 写回 → 在线命中

> 2026-12-07。状态：已验收（2026-12-08）。
> 验收：`docs/reports/e2-online-flywheel-acceptance.md`。
> 前置：Ch09 离线飞轮已完成并通过验收（`ch09-flywheel-acceptance.md`）。
> 本文不重复 Ch09 的离线实现，只定义如何把它变成**线上可运营的闭环**。

---

## 1. 背景

Ch09 已证明离线闭环可行：

```text
合成 badcase → low_conf_questions → 标准化/查重 → 人工审核
→ faq 写回 → build_kb → Chroma → 同题命中
```

但当前仍是“本地模拟”：

- 审核 API 默认关闭；
- 标准化靠手工跑脚本；
- 没有线上运营视图；
- 没有真实访客问题进入闭环的固定流程；
- 没有“写回后线上立刻能命中”的验收脚本。

E2 要把这条链路放到 **public demo + 服务器** 上跑通一次真实运营闭环。

## 2. 定义

E2 的“线上”指：

- **线上触发**：公网访客在 ecom demo 提问，低置信问题自动落 `low_conf_questions`；
- **半自动处理**：运营者定时跑批处理，人工审核，**不自动写回**；
- **在线命中**：审核通过后，FAQ 进入 Chroma；下一次相同/近似问题能检索到并引用 `faq-*`。

不做：

- 实时逐条入队；
- 自动生成答案并写回；
- 自动审批；
- 多级审批/角色权限；
- 训练模型。

边界必须写进报告：**线上触发 + 人工审核的半自动飞轮，不是全自动学习系统。**

## 3. 流程

```text
公网访客提问
  ├─ 知识证据弱 / 用户点踩 / 规则冲突
  ↓
low_conf_questions（pending）
  ↓ 定时/手工批处理
标准化 + 查重（scripts/flywheel.py）
  ↓
canonical pending（审核队列）
  ↓ 内部审核页 / CLI
approve → faq(pending) → 增量 sync_faq → Chroma
  ↓
canonical written_back，kb_version 变化
  ↓
同一问题再问 → 检索命中 faq-* → 回答引用
```

### 3.1 入口

复用现有入口，不新增：

- `knowledge.weak_fallback` → `retrieval_low_conf`；
- `POST /api/feedback` 点踩 → `feedback`；
- `rules_exit` 分歧/冲突 → `rule_conflict`。

### 3.2 批处理

沿用 `scripts/flywheel.py`：

```bash
uv run python scripts/flywheel.py --limit 100
```

- 只处理 `pending AND normalized IS NULL`；
- LLM 标准化 + embedding 查重；
- 失败行跳过，下一轮重试；
- 不做实时触发，避免线上请求多一次模型调用。

### 3.3 审核

沿用 `/#review` 页面和 `/api/review/*`：

- `pending` canonical 可 approve / reject；
- approve 写 `faq`，走 `sync_faq` 增量同步（只 embedding 这一条）；
- 同步失败保持 `approved + faq.pending`，可 retry；
- reject 终态；
- 不自动审核。

### 3.4 写回与命中

- `sync_faq` 只把 `faq-{id}` chunk embedding 并 upsert 进 Chroma；
- `faq.sync_status=synced`、`low_conf.status=written_back`；
- `kb_version` 仍按「静态语料 + 全部已审核 FAQ」重算；
- 全量 `build_kb` 只用于初次建库/清理 stale chunk，不再阻塞单条审核；
- 下一问检索到 FAQ，`citation_ids` 中出现 `faq-*`。

## 4. 访问与安全

审核会写知识库，**不能暴露给公网**。

推荐：

- `ENABLE_REVIEW_API=true`，但 Caddy 继续对 `/api/review/*` 返回 403；
- 运营者通过 SSH 隧道访问 `http://127.0.0.1:8082/#review`；
- 公网只保留客服聊天和必要的读接口；
- `#review` 页面本身是静态 hash 路由，公网打开也拿不到数据（API 403）。

批处理同样只在服务器执行，不新增公网管理接口。

> 不把 review API 放进公网白名单；这与 AI 归因不同：归因是只读展示，
> 审核是写知识库。

## 5. 运营与可观测性

新增一个只读统计入口（CLI 或内部 API，二选一）：

```text
pending_raw          还没标准化的原话数
pending_canonical    待审核的 canonical 数
approved             审核通过但未同步数
written_back         已写回数
rejected             已驳回数
faq_total            已审核 FAQ 数
kb_version           当前知识库版本
last_reviewed_at     最近审核时间
```

建议实现为 `scripts/flywheel_stats.py`，直接读 SQLite + `current_kb_version()`；
不新增公网接口。

## 6. 验收

### 6.1 功能验收

1. 公网问一个知识库没有的问题 → fallback → `low_conf_questions` 多一行；
2. 跑 `scripts/flywheel.py --limit` → 生成 canonical，同义问题合并；
3. 内部审核页通过一条 → `faq` 多一行，`written_back`，`kb_version` 变化；
4. 同一问题再问 → 检索命中 `faq-*`，回答引用它；
5. 驳回一条 → 不进入知识库，后续同义问题只累加。

### 6.2 指标验收

选 5–10 条真实/半真实低置信问题，记录：

- 写回前：hit@3、answer recall、FAQ citation hit、out-of-kb refusal；
- 写回后：同 fixture、同 dataset_hash；
- 44 条确定性回归仍为 44/44；
- `kb_version` 前后不同。

目标不是追求大分数，而是证明：

- 低置信问题能进入池子；
- 人工审核能写回；
- 下一次线上提问能命中新 FAQ；
- 不破坏既有回归和拒答。

### 6.3 运营验收

- 审核 API 公网 403、本地隧道可用；
- 批处理脚本可重复执行，失败行可重试；
- 统计脚本能显示队列和 `kb_version`；
- 文档明确“半自动、非实时、无自动写回”。

## 7. 非目标

- 自动生成答案；
- 自动审批/自动上线；
- 实时逐条飞轮；
- 多租户/多级审批；
- 训练/微调模型；
- 用飞轮结果直接改静态 `data/kb/*.md`（FAQ 独立存表）。

## 8. 待确认

1. 批处理触发：手工 SSH，还是服务器 cron 每 15 分钟？
2. 审核入口：本地隧道（推荐），还是加 Basic Auth 的公网页？
3. 验收样本：只用真实访客问题，还是补 5 条合成问题保证覆盖？
4. 是否需要把 `flywheel_stats` 做成内部 API 给页面显示？
