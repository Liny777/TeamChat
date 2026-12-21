# TeamChat Backend (Python 3.12 · FastAPI)

基于 [技术架构设计.html](../docs/技术架构设计.html)（v2 评审闭环版）与 [技术架构评审.md](../docs/技术架构评审.md) 落地的模块化单体后端实现。

> **重要**：应用运行时已**彻底移除**自动建表 / 删表 / 建扩展（DDL）逻辑，且全部 15 张表、2 个序列与 Alembic 版本表均统一带 `team_work_` 前缀。部署前请先执行 [sql/schema_postgresql.sql](sql/schema_postgresql.sql) 手工建表（或使用 Alembic 迁移）。
>
> 完整离线跨架构打包与内网远程库部署步骤请参阅 [docs/内网镜像打包与部署清单.md](../docs/内网镜像打包与部署清单.md)。

## 内网 Docker 部署指南（推荐）

### 1. 构建 / 离线导出镜像（联网机执行）

```bash
# 确保前端单文件已构建
npm run build

# 构建后端镜像（支持内网 PyPI 镜像参数 PIP_INDEX_URL 与 BASE_IMAGE）
cd backend
docker build -t teamchat-backend:0.1.0 \
  --build-arg BASE_IMAGE=python:3.12-slim \
  --build-arg PIP_INDEX_URL= \
  .

# 若内网无法访问公网仓库，打包离线镜像并拷贝到内网机：
docker save -o teamchat-images.tar \
  teamchat-backend:0.1.0 \
  pgvector/pgvector:pg16 \
  redis:7-alpine \
  pgsty/minio:latest \
  nginx:1.27-alpine \
  python:3.12-slim
```

内网机导入镜像：

```bash
docker load -i teamchat-images.tar
```

### 2. 配置环境变量

```bash
cd backend
cp .env.example .env
# 编辑 .env，替换强密码、端口或内网私有仓库地址 / 外接数据库地址
```

### 3. DBA 手工建表与初始化（无自动建表）

```bash
# 使用具备 DDL 权限的管理员/DBA 账号执行完整建表脚本（全幂等）
psql "$ADMIN_PG_DSN" -v ON_ERROR_STOP=1 -f sql/schema_postgresql.sql

# 生产最小初始化（仅写入管理员、值班人与 system_settings 单例，不含虚假演示工单）
psql "$ADMIN_PG_DSN" -v ON_ERROR_STOP=1 -f sql/seed_minimal.sql

# （可选）若为内网演示环境需写入 11 人 / 9 域 13 模块 / 6 工单等演示数据：
TEAMCHAT_DATABASE_URL="postgresql+asyncpg://..." .venv/bin/python -m app.seed
```

> `sql/schema_postgresql.sql` 文件末尾附有**最小权限应用账号授权模板**（仅授予 `SELECT/INSERT/UPDATE/DELETE` 与序列 `USAGE/SELECT`，完全不需要 DDL 权限）。

### 4. 启动 Docker Compose 服务

**场景 A：内网外接远程 PostgreSQL（推荐）**

```bash
cd backend
docker compose -f docker-compose.intranet.yml up -d
# 如需同时启用只读代码快照沙箱：
# docker compose -f docker-compose.intranet.yml --profile sandbox up -d
```

服务清单（不启动本地 Postgres/Redis/MinIO，直连 `.env` 中的远程地址）：
- `frontend`（`teamchat-frontend:0.1.0`，Nginx `:${FRONTEND_PORT:-8080}`）：内置 `dist/` 静态前端并反向代理 `/api/` → `api:8000`
- `api`（`teamchat-backend:0.1.0`，FastAPI `:${API_PORT:-8000}`）
- `worker`（`teamchat-backend:0.1.0`，后台超时升级、Outbox 投递、过期孤立截图回收）
- `sandbox_service`（可选 `profiles: ["sandbox"]`，`network_mode: none` + 只读 `:ro` 代码快照）

**场景 B：本地全栈开发（含 Postgres + Redis + MinIO 容器）**

```bash
cd backend
docker compose up -d
```

> 本地开发全栈编排包含 `postgres`（`pgvector/pgvector:pg16`）、`redis`（`redis:7-alpine`）、`minio`（`pgsty/minio:latest`）及挂载 `../dist` 的 `nginx:1.27-alpine` 前端容器。

---

## 本地零 Docker 开发启动

默认使用异步 SQLite（`backend/.local_data/teamchat.db`），请先运行 Alembic 建表再启动：

```bash
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"

# 建表（首次）
.venv/bin/alembic upgrade head

# 写入演示种子数据（可选，或启动时设 TEAMCHAT_AUTO_SEED=true）
.venv/bin/python -m app.seed

# 启动 API（http://127.0.0.1:8000/docs）
.venv/bin/uvicorn app.main:app --reload --port 8000

# 另一终端启动独立 Worker
.venv/bin/python -m app.workers.runner
```

> 本地开发鉴权通过请求头 `X-Demo-User` 切换身份（ASCII 用户 ID，如 `u_lin`、`u_chen`、`u_lu`、`u_fang`）；生产环境设置 `TEAMCHAT_ALLOW_DEMO_AUTH=false` 后接入企业 SSO / JWT。

## 运行测试

```bash
.venv/bin/pytest -v tests
```

## 已落实的关键口径

- **无运行时 DDL**：启动与运行过程均不执行 `CREATE TABLE` / `DROP TABLE` / `CREATE EXTENSION`。
- **原始截图授权（确认 ①）**：允许提问者、当前处理人、协查人、值班人、模块主备、待交接目标及管理员查看；严禁进入问答草稿、公开问答或 AI 检索。
- **在途配置不追溯（确认 ②）**：修改值班人、升级阈值或模块负责人仅影响后续新分派/新升级，不影响在途工单既有 `due_at`。
- **AI 故障手工兜底**：连续失败 3 次触发 60 秒自动熔断，或管理员开启 `ai_degrade_mode='force_manual'`；未选模块问题 0 秒进入 `admin_triage`（`routing_source='fallback_manual'`），支持单笔 `/assign` 与批量 `POST /api/admin/tickets/batch-assign`。
- **严格状态与数据库约束**：正式答复仅允许 `in_progress`；每次交接拥有独立 `transfer_id` 与 `uq_active_transfer`；Wiki 手册与积分账本由 `uq_wiki_key`、`uq_wiki_title`、`uq_answer`、`uq_manual` 与 `ck_points` 联合强约束保障。
