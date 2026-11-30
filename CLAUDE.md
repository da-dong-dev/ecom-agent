# CLAUDE.md — 电商售后客服 Agent

退款、订单、物流、政策问答与转人工。核心原则：**规则负责确定性，模型负责理解与表达。**

## 目录

- `app/graph/`：LangGraph 主图、出口、规则节点
- `app/rules/`：退款资格与金额规则（纯函数）
- `app/tools/`：只读工具（订单、物流、库存、SKU）
- `app/core/`：会话、限流、预算、安全
- `app/api/`：HTTP 接口
- `client/`：React 前端
- `scripts/`：建库、seed、迁移
- `docs/superpowers/specs/`、`plans/`：设计与任务计划
- `docs/reports/`：验收与压测记录

## 常用命令

```bash
uv sync
uv run python scripts/init_db.py
uv run python scripts/seed.py
uv run uvicorn app.main:app --reload --port 8090
uv run pytest -q          # 1000+ 用例
uv run ruff check .
cd client && npm run typecheck && npm test
```

## 规则

1. **金额与日期不允许模型计算**：由服务端纯函数算，模型只判断资格/组织回答。
2. 规则能定论时（状态、类别、是否拆封）不追问原因；不确定才走 LLM 判断。
3. 工具只允许只读；白名单 4 个，兜底 ReAct 最多 4 步，不提供写操作。
4. 越权会话、猜 ID 一律 404，不泄露资源是否存在。
5. 改功能前先改 `docs/superpowers/specs/` 和 `plans/`，再改代码。
6. `.env` 改动后必须 `--force-recreate`；公网 `/api/eval/*` 保持 403。
7. 不要自动 commit，提交由用户明确指示。

## 已知坑

- 评测前重跑 `scripts/seed_eval.py`，否则签收天数漂移。
- backend 重建后 frontend 要 `--force-recreate`，否则 nginx 缓存旧 IP 导致 502。
- SQLite 单文件挂 `./data`，重建容器不丢数据；不要随意改表结构，改就走迁移脚本。
