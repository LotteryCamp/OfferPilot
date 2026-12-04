# 本地安装与配置

本文说明在本地准备 OfferPilot 开发环境的步骤：依赖、数据库初始化、环境变量与启动命令。后端接口与业务流程见[后端说明](../backend/README.md)，前端模块与业务联调见[前端开发与联调指南](frontend/development.md)。

## 前置条件

| 组件 | 版本 | 用途 |
| :--- | :--- | :--- |
| Python | 3.13 | 后端运行时 |
| uv | 最新稳定版 | 后端依赖管理与命令执行 |
| PostgreSQL | 16 及以上 | 业务数据库 |
| Node.js | 24 | 前端开发服务器与构建 |
| npm | 11 | 前端依赖管理 |
| Docker | 最新稳定版 | 启动本地 PostgreSQL，可用已有 PostgreSQL 实例替代 |

## 获取代码

```bash
git clone https://github.com/LotteryCamp/OfferPilot.git
cd OfferPilot
```

后端的命令在 `backend/` 目录执行，前端的命令在 `frontend/` 目录执行。

## 后端

### 安装依赖

```bash
cd backend
uv sync
```

`uv` 依据 `backend/.python-version` 使用 Python 3.13。

来源读取使用无头 Chromium，安装后端依赖后安装浏览器：

```bash
uv run playwright install chromium
```

### 启动数据库

```bash
export POSTGRES_PASSWORD='postgres'
cd db
docker compose up -d --wait
cd ..
```

Compose 定义位于 `backend/db/docker-compose.yml`，启动 PostgreSQL 16，创建 `offerpilot` 数据库，超级用户为 `postgres`，仅监听 `127.0.0.1:5432`，数据保存在命名卷 `offerpilot_pgdata`。`--wait` 会等到 Compose 中的健康检查通过后再返回，确保后续迁移与 `psql` 可以连接。`POSTGRES_PASSWORD` 是数据库所有者口令，示例值为默认口令 `postgres`；自定义时就地替换，后文连接串通过该变量取值。该变量只在数据卷首次初始化时生效，修改已有数据卷的口令需要使用 PostgreSQL 的 `ALTER ROLE`。

PowerShell 使用 `$env:POSTGRES_PASSWORD = 'postgres'`。

使用已有 PostgreSQL 16 实例时跳过此步，自行创建 `offerpilot` 数据库，并以实际口令设置 `POSTGRES_PASSWORD`。

### 应用迁移与参考数据

```bash
export DATABASE_URL="postgresql://postgres:${POSTGRES_PASSWORD}@127.0.0.1:5432/offerpilot"
uv run python db/migrate.py migrate
uv run python db/migrate.py seed
```

`migrate` 按文件名顺序执行 `db/migrations` 中尚未应用的迁移，成功版本与校验和记录在 `ops.schema_version`。`seed` 写入事项类型与已发布模板版本。`uv run python db/migrate.py status` 查看迁移状态，`migrate --dry-run` 只列出待执行迁移。

### 创建应用角色

```bash
psql "$DATABASE_URL" -f db/dev/roles.sql
```

以数据库所有者执行一次。脚本创建非所有者登录角色 `offerpilot_app`，授予 `core`、`ops` 模式的访问权限与账户表所需的列级授权。API 以该角色连接，行级安全才会生效。开发默认口令写在 `db/dev/roles.sql`；部署时通过 `psql -v app_password=...` 注入生产口令，见 [Docker 部署](deployment.md)。

未安装 `psql` 时，可在 `backend/db/` 目录通过容器执行：

```bash
docker compose exec -T postgres psql -U postgres -d offerpilot < dev/roles.sql
```

### 配置环境变量

```bash
export OFFERPILOT_DATABASE_URL='postgresql://offerpilot_app:<roles.sql 中的口令>@127.0.0.1:5432/offerpilot'
```

后端从进程环境读取配置，不自动加载 `.env` 文件。`backend/.env.example` 列出全部变量，默认值与完整说明见[后端配置](../backend/README.md#配置)。设置 `OFFERPILOT_CONFIG_FILE` 后，模型、登录会话、限流、时区与来源发现配置可由 YAML 文件覆盖并在运行时热更新，见[运行配置](backend/configuration.md)。PowerShell 使用 `$env:OFFERPILOT_DATABASE_URL = '...'` 设置变量。

Agent 分析需要 OpenAI 兼容模型服务，配置以下变量：

| 变量 | 说明 |
| :--- | :--- |
| `OFFERPILOT_MODEL_API_URL` | 模型服务地址 |
| `OFFERPILOT_MODEL_NAME` | 模型名称 |
| `OFFERPILOT_MODEL_API_KEY` | 服务密钥 |
| `OFFERPILOT_MODEL_PROVIDER` | 服务商名称，写入模型事实访问授权披露 |
| `OFFERPILOT_MODEL_TIMEOUT_SECONDS` | 单次模型请求超时，默认 `180` 秒 |

未配置模型服务时，Agent 运行返回 `MODEL_ERROR`，其余接口正常工作。

自动发现公开来源需要 Redis 与 RQ worker：

```bash
export OFFERPILOT_REDIS_URL='redis://127.0.0.1:6379/0'
export OFFERPILOT_SOURCE_SEARCH_PROVIDER='bocha'
export OFFERPILOT_BOCHA_API_KEY='<搜索服务密钥>'
```

### 启动

```bash
uv run backend
```

服务默认监听 `127.0.0.1:8000`，监听地址与端口可通过 `OFFERPILOT_HOST`、`OFFERPILOT_PORT` 修改。健康检查：

```bash
curl http://127.0.0.1:8000/healthz
```

响应为 `{"status": "ok"}`。Swagger UI 位于 `/docs`，OpenAPI 描述位于 `/openapi.json`。

另开一个终端启动发现与巡检 worker：

```bash
uv run rq worker --with-scheduler discovery refresh
```

Redis 未启动时 API 与手动读取、分析仍可用，来源发现接口返回 `503 discovery_queue_unavailable`。

### 账户初始化

注册接口创建的普通账户立即生效，并自动获得个人工作区。首个管理员通过命令行创建，初始密码只从环境变量读取：

```bash
export OFFERPILOT_ADMIN_PASSWORD='<初始密码>'
uv run offerpilot-admin create --email admin@example.com --display-name 系统管理员
```

写入演示账户与演示事项：

```bash
uv run python db/migrate.py seed --demo
```

该命令使用数据库所有者连接，即上面导出的 `DATABASE_URL`。演示账户为 `demo@example.com`，口令见[后端账户初始化](../backend/README.md#账户初始化)。演示数据只用于本地演示与联调。

### 测试

后端集成测试直接访问真实 PostgreSQL，不使用替身数据层，并会清空重建业务表，须使用独立测试库。

```bash
docker exec offerpilot-db createdb -U postgres offerpilot_test
export OFFERPILOT_TEST_ADMIN_DATABASE_URL="postgresql://postgres:${POSTGRES_PASSWORD}@127.0.0.1:5432/offerpilot_test"
uv run python db/migrate.py --dsn "$OFFERPILOT_TEST_ADMIN_DATABASE_URL" migrate
uv run python db/migrate.py --dsn "$OFFERPILOT_TEST_ADMIN_DATABASE_URL" seed
psql "$OFFERPILOT_TEST_ADMIN_DATABASE_URL" -f db/dev/roles.sql
export OFFERPILOT_TEST_DATABASE_URL='postgresql://offerpilot_app:<roles.sql 中的口令>@127.0.0.1:5432/offerpilot_test'
uv run pytest tests -q
```

使用已有 PostgreSQL 实例时，以 `createdb` 与 `psql` 完成相同的数据库创建、迁移、参考数据与应用角色授权。未设置两个测试库变量时，数据库相关用例跳过。来源渲染用例使用上一步安装的本地 Chromium。

队列测试使用真实 Redis，连接串通过独立数据库编号隔离，测试开始与结束都会清空该库。本地以 6380 端口启动 Redis 7，避免与开发用的默认 6379 端口混淆：

```bash
docker run -d --name offerpilot-test-redis -p 6380:6379 redis:7-alpine
export OFFERPILOT_TEST_REDIS_URL='redis://127.0.0.1:6380/15'
uv run pytest tests/test_jobs_queue.py -q
```

未设置该变量时队列测试跳过。CI 通过 Redis 7 service container 映射到 6380 并提供同一连接串。

统计覆盖率：

```bash
uv run pytest tests -q --cov --cov-report=term-missing
```

覆盖率统计 `src/backend` 的行覆盖率，门槛为 60%。

### 检查

```bash
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

## 前端

### 安装与启动

```bash
cd frontend
npm ci
test -e .env.local || cp .env.example .env.local
npm run dev
```

PowerShell 使用 `if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }`。已存在的 `.env.local` 不会被覆盖；需要重新生成时，先删除或移走现有文件再执行复制。开发服务器监听 `127.0.0.1:5173`，打开终端输出的地址。`.env.local` 只保存可公开的前端配置，模型密钥与身份凭据由后端管理。默认配置不连接业务服务，受保护页面提示无法确认登录状态。登录和注册表单可填写与校验，连接后端后才能建立有效会话和事项数据。

### 连接本地后端

在 `.env.local` 中启用开发联调并指向后端，然后重启开发服务器：

```dotenv
API_PROXY_TARGET=http://127.0.0.1:8000
```

开发代理会改写 `Host`。启动后端前，在后端进程的环境中允许实际使用的开发服务器来源：

```bash
export OFFERPILOT_ALLOWED_ORIGINS='http://127.0.0.1:5173,http://localhost:5173'
```

PowerShell 使用 `$env:OFFERPILOT_ALLOWED_ORIGINS = 'http://127.0.0.1:5173,http://localhost:5173'`。修改后需重启后端。

开发服务器同源转发 `/api`，登录态通过 `offerpilot_session` Cookie 维持。打开 `/register` 注册或 `/login` 登录，进入个人事项工作台；刷新时向服务端核对会话。真实事项联调与浏览器验收见[前端开发与联调指南](frontend/development.md)。

### 检查与构建

```bash
npm run lint
npm run format:check
npm run type-check
npm run test:unit
npm run build
```

浏览器测试首次需要安装 Chromium：

```bash
npx playwright install chromium
npm run test:e2e
```

Windows 已安装 Edge 时，可将 `PLAYWRIGHT_CHANNEL` 设为 `msedge`，使用现有浏览器执行测试。

## 相关文档

- [后端说明](../backend/README.md)：接口、完整环境变量表、测试与演示边界。
- [前端开发与联调指南](frontend/development.md)：真实事项联调、Agent 超时与反向代理配置。
- [工作区集成约定](frontend/workspace-integration.md)：模块接入与事项 HTTP 契约。
