# TeamChat Backend (Python 3.12 · FastAPI)

基于 [技术架构设计.html](../docs/技术架构设计.html)（v2 评审闭环版）与 [技术架构评审.md](../docs/技术架构评审.md) 落地的模块化单体后端第一阶段实现。

## 本地零 Docker 启动

默认使用异步 SQLite（`backend/.local_data/teamchat.db`），启动时自动建表并幂等写入与前端原型一致的种子数据（11 位成员、9 大责任域 / 13 子模块、19 篇历史知识、6 条演示工单）。

```bash
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"

# 启动 API（http://127.0.0.1:8000/docs）
.venv/bin/uvicorn app.main:app --reload --port 8000

# 另一终端启动独立 Worker（超时升级、Outbox 投递、孤立截图回收）
.venv/bin/python -m app.workers.runner
```

> 本地开发鉴权通过请求头 `X-Demo-User` 切换身份（如 `林知远`、`陈默`、`陆辰`、`方可`），生产环境设置 `TEAMCHAT_ALLOW_DEMO_AUTH=false` 后接入企业 SSO / JWT。

## 运行测试

```bash
.venv/bin/pytest -v tests
```

## Alembic 数据库迁移

```bash
.venv/bin/alembic upgrade head
```

切换 PostgreSQL 16 + pgvector：

```bash
export TEAMCHAT_DATABASE_URL="postgresql+asyncpg://teamchat:teamchat_dev_password@localhost:5432/teamchat"
.venv/bin/alembic upgrade head
```

## Docker Compose 全栈编排

```bash
cd backend
docker compose up -d
```

包含：
- `postgres` (`pgvector/pgvector:pg16`)
- `redis` (`redis:7-alpine`)
- `minio` (`minio/minio:latest`)
- `api` (FastAPI)
- `worker` (升级巡检 / Outbox / 附件 GC)
- `sandbox_service` (`network_mode: none` + 只读 `:ro` 代码快照 + 共享 Unix Domain Socket 目录，落实评审 #9)

## 已落实的关键口径

- **原始截图授权（确认 ①）**：允许提问者、当前处理人、协查人、值班人、模块主备、待交接目标及管理员查看；严禁进入问答草稿、公开问答或 AI 检索。
- **在途配置不追溯（确认 ②）**：修改值班人、升级阈值或模块负责人仅影响后续新分派/新升级，不影响在途工单既有 `due_at`。
- **AI 故障手工兜底**：连续失败 3 次触发 60 秒自动熔断，或管理员开启 `ai_degrade_mode='force_manual'`；未选模块问题 0 秒进入 `admin_triage`（`routing_source='fallback_manual'`），支持单笔 `/assign` 与批量 `POST /api/admin/tickets/batch-assign`。
- **严格状态与数据库约束**：正式答复仅允许 `in_progress`；每次交接拥有独立 `transfer_id` 与 `uq_active_transfer`；Wiki 手册与积分账本由 `uq_wiki_key`、`uq_wiki_title`、`uq_answer`、`uq_manual` 与 `ck_points` 联合强约束保障。
