# 实施计划：E2 线上数据飞轮

> 2026-12-07。对应 spec：`specs/2026-12-07-e2-online-flywheel-design.md`。
> 状态：已验收（2026-12-08），报告 `docs/reports/e2-online-flywheel-acceptance.md`。
> 前置：Ch09 已合并并验收；不重复实现落池/标准化/审核/写回。
> 目标：在服务器和 public demo 上跑通一次“线上触发 → 人工审核 → 在线命中”。

---

## Task 0：基线与开关核对

**目的：** 确认服务器上的 Ch09 能力和当前配置，避免在错误基线上做验收。

- [ ] 确认 ecom main 已包含 Ch09（`app/core/flywheel.py`、`app/core/review.py`、`client/src/pages/ReviewPage.tsx`）。
- [ ] 确认 `.env`：
  - `ENABLE_REVIEW_API=false`（默认；验收时临时 true）
  - `ENABLE_EVAL_API=true`（用于命中验证）
- [ ] 备份 `data/app.db` 和 Chroma 集合。
- [ ] 跑基线：

```bash
uv run pytest -q
uv run python scripts/flywheel.py --help
uv run python scripts/review.py list
```

验收：服务健康，review/CLI 可用，`low_conf_questions` 可读。

## Task 1：运营统计脚本

**目的：** 不用翻数据库就能看到飞轮是否在转。

**Files**

- 新建：`scripts/flywheel_stats.py`
- 新建：`tests/scripts/test_flywheel_stats.py`（如测试目录已有 scripts 结构）

**输出**

```json
{
  "pending_raw": 12,
  "pending_canonical": 4,
  "approved": 1,
  "written_back": 3,
  "rejected": 2,
  "faq_total": 4,
  "kb_version": "865da1a0b66e",
  "last_reviewed_at": "..."
}
```

**实现**

- 直接读 SQLite（`app.db`），不新增公网 API；
- `kb_version` 复用 `current_kb_version()`；
- 支持 `--json`，默认人类可读；
- 只读，不写库。

**验证**

```bash
uv run python scripts/flywheel_stats.py
uv run pytest tests/scripts -q
```

## Task 2：批处理运行手册

**目的：** 把 `scripts/flywheel.py` 变成可重复的运营动作。

- [ ] 在服务器上执行（容器内）：

```bash
docker compose -f docker-compose.server.yml exec -T backend \
  .venv/bin/python scripts/flywheel.py --limit 100
```

- [ ] 记录处理前后统计（Task 1）；
- [ ] 失败行留在池子，下一轮自动重试；
- [ ] 可选：加 cron/systemd timer，每 15 分钟跑一次；首版建议手工，避免自动批处理干扰演示。

**验证**

- pending_raw 下降；
- canonical 增加；
- 同义问题 occurrence 累加；
- 无异常堆栈。

## Task 3：审核入口加固

**目的：** 运营者能用审核页，公网拿不到审核数据。

- [ ] 服务器 `.env` 临时设 `ENABLE_REVIEW_API=true`；
- [ ] Caddy 对 `/api/review/*` 保持 403（公网）；
- [ ] 本地隧道访问：

```bash
ssh -N -L 8082:127.0.0.1:8082 ubuntu@43.161.250.121
# 浏览器 http://127.0.0.1:8082/#review
```

- [ ] 验证公网：

```bash
curl -sS -o /dev/null -w '%{http_code}\n' https://ecom.da-dong.com/api/review/queue
# 预期 403
```

- [ ] 验收后决定是否把 `ENABLE_REVIEW_API` 恢复 false；不影响已写回 FAQ。

## Task 4：写回后命中验证

> 已实现增量同步：审核通过只 embedding 新增 `faq-{id}`，不再全量重算 58 条静态 chunk；
> `build_kb` 保留给初次建库和 stale 清理。审核一条从几十秒降到约 1–2 秒。

**目的：** 证明 FAQ 不只是写进数据库，而是真的能被检索到。

**方案 A（推荐，轻量）**

- 新建 `scripts/check_flywheel_hit.py`：
  - 输入 `--question` 和 `--base-url`；
  - 调 `/api/eval/chat`（或 `/api/chat`）；
  - 输出 route、references/citations、是否出现 `faq-*`；
  - 只读，不写库。

**方案 B（复用现有）**

- 用 `scripts/eval_flywheel.py` 的 fixture 机制：
  - 新建 `data/eval/e2_online_cases.yaml`（5–10 条真实/半真实问题 + 期望关键词）；
  - 写回前跑 before，写回后跑 after；
  - 复用 hit@3 / citation_hit / refusal 指标。

验收：

```bash
# 写回后，同一问题应命中 faq-*
uv run python scripts/check_flywheel_hit.py --question "支持以旧换新吗"
```

## Task 5：E2 端到端验收

**目的：** 在服务器上跑一次完整闭环，产出报告。

- [ ] 选 5–10 条问题：
  - 优先来自 public demo 的真实低置信问题；
  - 不足时补合成问题，并在报告标注；
- [ ] 记录写回前指标（hit@3 / citation / refusal / kb_version）；
- [ ] 批处理 → 审核通过 3–5 条 → 写回；
- [ ] 同一批问题再问，记录写回后指标；
- [ ] 跑 44 条确定性回归；
- [ ] 写 `docs/reports/e2-online-flywheel-acceptance.md`：
  - 触发来源（真实/合成）；
  - 队列状态；
  - 写回前后指标；
  - `kb_version`；
  - 失败/驳回样本；
  - 明确“半自动、人工审核、非实时”。

## Task 6：文档与面试口径

- [ ] 更新 README / 项目进度文档；
- [ ] 更新交接文档；
- [ ] 面试口径：
  - 低置信入口（知识弱证据 / 点踩 / 规则冲突）；
  - 标准化 + embedding 查重；
  - 人工审核，不自动写回；
  - FAQ 写回 Chroma，`kb_version` 变化；
  - 同题命中 `faq-*`；
  - 边界：半自动、无真实流量时用合成样本，不能吹成全自动学习。

---

## 验收清单

- [ ] 公网低置信问题能落池；
- [ ] 批处理生成 canonical；
- [ ] 审核通过写 FAQ 并同步 Chroma；
- [ ] 同一问题命中 `faq-*`；
- [ ] 公网 review API 403，本地隧道可用；
- [ ] 44 条回归不退化；
- [ ] 统计脚本可读；
- [ ] 文档明确边界。
