# Docker 部署

本文说明两种部署方式。单容器镜像适合已有 PostgreSQL 的用户，一条 `docker run` 完成初始化与启动；Docker Compose 方式由 Compose 管理 PostgreSQL、后端、前端与一次性初始化任务。两种方式都由宿主机已有的反向代理负责域名与 TLS。

## 单容器快速部署

单容器镜像 `ghcr.io/lotterycamp/offerpilot-app` 内含前端 Nginx、后端与数据库初始化逻辑，连接外部 PostgreSQL。

```mermaid
flowchart LR
    Browser[浏览器] --> Proxy[宿主机反向代理<br/>可选 TLS 终止]
    Proxy --> App[offerpilot-app<br/>Nginx + FastAPI]
    App --> DB[(外部 PostgreSQL)]
```

### 前置条件

| 组件 | 要求 |
| :--- | :--- |
| Docker | Docker Engine 24 及以上 |
| PostgreSQL | 16，数据库编码 UTF8 |
| 数据库账户 | 数据库所有者，具有 `CREATEROLE`；容器用它执行迁移并创建 `offerpilot_app` 角色 |
| 镜像仓库 | 能拉取 `ghcr.io/lotterycamp/offerpilot-app`；私有包需先 `docker login ghcr.io` |

准备数据库（在 PostgreSQL 中执行）：

```sql
CREATE USER offerpilot_owner WITH PASSWORD '<数据库口令>';
CREATE DATABASE offerpilot OWNER offerpilot_owner;
ALTER USER offerpilot_owner CREATEROLE;
```

`ALTER USER ... CREATEROLE` 需要由超级用户执行。托管 PostgreSQL 若不允许创建角色，需要由管理员预先创建 `offerpilot_app` 角色并授予 `backend/db/dev/roles.sql` 中的权限。

### 启动

```bash
docker run -d \
  --name offerpilot \
  --restart unless-stopped \
  -p 127.0.0.1:8080:8080 \
  -v offerpilot-data:/data \
  -e OFFERPILOT_DATABASE_URL="postgresql://offerpilot_owner:<数据库口令>@postgres-host:5432/offerpilot" \
  -e OFFERPILOT_PUBLIC_ORIGIN="http://localhost:8080" \
  ghcr.io/lotterycamp/offerpilot-app:latest
```

- `OFFERPILOT_DATABASE_URL` 是所有者连接串，口令需按 URL 规则转义。容器只在初始化阶段使用它，应用运行使用生成的 `offerpilot_app` 角色。
- `OFFERPILOT_PUBLIC_ORIGIN` 必须与浏览器地址的协议、域名、端口完全一致，不能带路径。
- `OFFERPILOT_COOKIE_SECURE` 由容器根据来源自动设置：`https://` 为 `true`，`http://` 为 `false`。
- `/data` 保存应用角色口令与管理员界面写入的运行配置；数据库数据在外部 PostgreSQL。删除该卷会生成新的应用角色口令，下次启动时重置 `offerpilot_app` 的口令，已有数据库数据不受影响。
- 端口只绑定 `127.0.0.1`。公网访问由宿主机反向代理转发到该端口，配置见下文 Compose 首次部署的步骤 5。

容器启动时依次执行：

1. 等待 PostgreSQL 可连接。
2. 执行 `db/migrate.py migrate` 与 `seed`。
3. 执行 `db/dev/roles.sql`，创建或更新 `offerpilot_app` 角色并授权。
4. 若不存在管理员账户，创建首个管理员。
5. 启动后端与前端 Nginx。

首个管理员的邮箱与初始密码输出到容器日志：

```bash
docker logs offerpilot
```

初始密码只显示一次，登录后应立即修改。该步骤只在没有管理员时执行，重建容器不会重复创建。可用以下环境变量指定初始账户：

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `OFFERPILOT_ADMIN_EMAIL` | `admin@example.com` | 首个管理员邮箱 |
| `OFFERPILOT_ADMIN_NAME` | `Admin` | 显示名 |
| `OFFERPILOT_ADMIN_PASSWORD` | 随机生成 | 初始密码；未设置时输出到日志 |

### 环境变量

| 变量 | 必需 | 说明 |
| :--- | :--- | :--- |
| `OFFERPILOT_DATABASE_URL` | 是 | PostgreSQL 所有者连接串 |
| `OFFERPILOT_PUBLIC_ORIGIN` | 否 | 默认 `http://localhost:8080` |
| `OFFERPILOT_MODEL_PROVIDER` | 否 | 模型服务名称 |
| `OFFERPILOT_MODEL_NAME` | 否 | 模型名称 |
| `OFFERPILOT_MODEL_API_URL` | 否 | OpenAI 兼容接口地址 |
| `OFFERPILOT_MODEL_API_KEY` | 否 | 模型服务密钥 |
| `OFFERPILOT_MODEL_TIMEOUT_SECONDS` | 否 | 默认 `180` |

模型服务留空时 Agent 分析返回 `MODEL_ERROR`，其余接口正常工作。登录管理员账户后可通过 `PATCH /api/v1/admin/settings` 修改模型、会话、限流与时区配置；这些值写入 `/data/config.yaml` 并热更新。

### 升级

```bash
docker pull ghcr.io/lotterycamp/offerpilot-app:v0.2.0
docker stop offerpilot
docker rm offerpilot
docker run -d \
  --name offerpilot \
  --restart unless-stopped \
  -p 127.0.0.1:8080:8080 \
  -v offerpilot-data:/data \
  -e OFFERPILOT_DATABASE_URL="postgresql://offerpilot_owner:<数据库口令>@postgres-host:5432/offerpilot" \
  -e OFFERPILOT_PUBLIC_ORIGIN="https://offerpilot.example.com" \
  ghcr.io/lotterycamp/offerpilot-app:v0.2.0
```

容器重新执行迁移与授权，`/data` 与外部数据库保留。`latest` 跟随最近一次 `v*` 发布，生产环境应固定版本标签。

## Compose 部署

以下方式由 Docker Compose 管理 PostgreSQL、后端、前端与一次性初始化任务。

### 架构

```mermaid
flowchart LR
    Browser[浏览器] --> Proxy[宿主机反向代理<br/>TLS 终止]
    Proxy --> Frontend[frontend<br/>Nginx 静态文件与 /api 转发]
    Frontend --> Backend[backend<br/>FastAPI]
    Backend --> DB[(PostgreSQL)]
    Migrate[一次性任务<br/>migrate 与 db-role] --> DB
```

- `frontend` 对外只绑定 `127.0.0.1:8080`，由宿主机反向代理转发公网流量。
- `backend` 与 `db` 不向宿主机暴露端口。
- `migrate` 执行数据库迁移与参考数据种子，`db-role` 创建受行级安全约束的应用角色。两者在每次启动时各执行一次，重复执行是幂等的。
- 数据库数据保存在命名卷 `offerpilot_pgdata`，运行配置保存在命名卷 `offerpilot_config`。

### Compose 前置条件

| 组件 | 要求 |
| :--- | :--- |
| 服务器 | Linux，可访问 GHCR 与模型服务地址 |
| Docker | Docker Engine 24 及以上 |
| Compose | Docker Compose v2.24 及以上 |
| 域名 | 已解析到服务器，宿主机反向代理持有有效证书 |
| 镜像仓库 | 能够拉取 `ghcr.io/lotterycamp/offerpilot-backend` 与 `ghcr.io/lotterycamp/offerpilot-frontend` |
| PostgreSQL 镜像 | 能够拉取 `postgres:16`；服务器无法访问 Docker Hub 时，改用可访问的镜像地址或配置镜像加速 |

镜像只构建 `linux/amd64`。其他架构需要在 `docker-publish.yml` 中增加 `platforms` 并重新发布。

### 部署文件

下表列出两种部署方式涉及的文件。

| 文件 | 用途 |
| :--- | :--- |
| `Dockerfile` | 单容器镜像：前端构建、后端与运行时进程管理 |
| `deploy/entrypoint.sh` | 单容器初始化：迁移、应用角色与首个管理员 |
| `deploy/nginx.conf` | 单容器内的 SPA 回退、`/api` 转发与 Agent 分析超时 |
| `deploy/nginx-main.conf` | 单容器 Nginx 主配置与日志输出 |
| `deploy/supervisord.conf` | 单容器后端与 Nginx 进程管理 |
| `.dockerignore` | 单容器构建上下文 |
| `compose.yaml` | Compose 服务、网络、数据卷、启动顺序与健康检查 |
| `compose.env.example` | Compose 环境变量模板 |
| `backend/Dockerfile` | 后端镜像，同时用于迁移任务 |
| `frontend/Dockerfile` | 前端构建与 Nginx 运行镜像 |
| `frontend/nginx.conf` | Compose 前端的 SPA 回退、`/api` 转发与 Agent 分析超时 |
| `.github/workflows/docker-publish.yml` | 推送 `v*` 标签时构建并推送 backend、frontend 与 app 镜像 |
| `backend/db/dev/roles.sql` | 应用角色与授权；部署时注入生产口令 |

### Compose 首次部署

#### 1. 获取部署文件

```bash
git clone https://github.com/LotteryCamp/OfferPilot.git
cd OfferPilot
```

服务器只需要 `compose.yaml`、`compose.env.example` 与 `backend/db/dev/roles.sql`；完整仓库便于核对版本与后续升级。

#### 2. 配置环境变量

```bash
cp compose.env.example .env
chmod 600 .env
```

编辑 `.env`，至少填写以下内容：

| 变量 | 说明 |
| :--- | :--- |
| `OFFERPILOT_IMAGE_TAG` | GHCR 上的版本标签，例如 `v0.1.0`；不要使用浮动标签 |
| `OFFERPILOT_PUBLIC_ORIGIN` | 浏览器实际访问的来源，例如 `https://offerpilot.example.com`；协议、域名、端口必须完全一致，不能带路径 |
| `POSTGRES_PASSWORD` | PostgreSQL 所有者口令 |
| `OFFERPILOT_APP_PASSWORD` | 应用角色 `offerpilot_app` 的口令 |
| `OFFERPILOT_MODEL_API_URL` | OpenAI 兼容模型服务地址；留空时 Agent 分析返回 `MODEL_ERROR` |
| `OFFERPILOT_MODEL_NAME` | 模型名称 |
| `OFFERPILOT_MODEL_API_KEY` | 模型服务密钥 |

两个数据库口令会作为连接串的一部分使用，须为 URL 安全字符。生成方式：

```bash
openssl rand -hex 24
```

`OFFERPILOT_FRONTEND_PORT` 默认 `8080`，仅在宿主机反向代理使用其他端口时修改。

镜像由推送 `v*` 标签触发构建，同时更新 `latest` 标签。维护者发布时执行 `git tag v0.1.0 && git push origin v0.1.0`。在仓库的 Actions 页面确认构建成功，并在 Packages 页面确认对应版本标签存在后再部署。

#### 3. 登录 GHCR

组织或仓库的 GHCR 包为公开时跳过此步。包为私有时，使用具备 `read:packages` 权限的 GitHub Token 登录：

```bash
echo '<token>' | docker login ghcr.io -u <github-username> --password-stdin
```

包可见性在 GitHub 仓库的 Packages 页面调整。

#### 4. 启动

```bash
docker compose pull
docker compose up -d
```

`migrate` 与 `db-role` 属于一次性任务，正常退出码为 0。查看状态：

```bash
docker compose ps --all
```

`db`、`backend`、`frontend` 显示 `healthy`，`migrate` 与 `db-role` 显示 `exited (0)` 时部署完成。初始化失败时查看日志：

```bash
docker compose logs migrate db-role
```

#### 5. 配置宿主机反向代理

宿主机反向代理转发到 `http://127.0.0.1:8080`，并保留以下请求头：

```nginx
server {
    listen 443 ssl;
    http2 on;
    server_name offerpilot.example.com;

    ssl_certificate     /etc/letsencrypt/live/offerpilot.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/offerpilot.example.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_read_timeout 450s;
        proxy_send_timeout 450s;
    }
}
```

- 反向代理须保留公网 `Host`，并把 `X-Forwarded-Proto` 设为 `https`。`OFFERPILOT_PUBLIC_ORIGIN` 同时参与状态变更请求的来源校验；三者不一致时会返回 `403 csrf_origin_rejected`。
- `X-Forwarded-For` 应写入客户端地址。该头用于登录限流；覆盖为 `$remote_addr` 可以避免所有用户共享同一限流计数。若使用追加方式，记录到后端的是反向代理地址，登录限流会按代理地址累计。
- `proxy_read_timeout` 与 `proxy_send_timeout` 至少 450 秒，覆盖 Agent 分析请求。Caddy 等其他反向代理需设置等价的响应时限。
- 两种部署的前端 Nginx 均已为 `/api/v1/matters/<id>/agent-runs` 单独设置 450 秒超时，其他 API 为 60 秒。

#### 6. 创建首个管理员

```bash
docker compose run --rm -e OFFERPILOT_ADMIN_PASSWORD='<初始密码>' backend \
  offerpilot-admin create --email admin@example.com --display-name 系统管理员
```

命令通过环境变量读取初始密码。执行后使用该账户登录 `https://offerpilot.example.com`。普通账户通过注册接口创建并自动获得个人工作区。

### Compose 环境变量

`compose.yaml` 中固定的后端配置：

| 变量 | 值 | 说明 |
| :--- | :--- | :--- |
| `OFFERPILOT_HOST` | `0.0.0.0` | 容器内监听地址 |
| `OFFERPILOT_PORT` | `8000` | 容器内监听端口 |
| `OFFERPILOT_COOKIE_SECURE` | `true` | 会话 Cookie 仅通过 HTTPS 发送 |
| `OFFERPILOT_CONFIG_FILE` | `/data/config.yaml` | 管理员界面写入的运行配置文件 |
| `FORWARDED_ALLOW_IPS` | `172.28.0.0/24` | 信任 `edge` 网络转发的代理头 |

`FORWARDED_ALLOW_IPS` 与 `compose.yaml` 中 `edge` 网络的子网一致。若 `172.28.0.0/24` 与宿主机已有网络冲突，修改 `edge` 子网时需要同时修改此变量。应用不读取其他来源的转发头。

模型服务可通过 `.env` 设置。模型、会话、登录限流与时区也可以在登录管理员账户后通过 `PATCH /api/v1/admin/settings` 修改；这些字段写入运行配置文件，并支持热更新，配置文件中的值优先于环境变量。首次启动时 `/data/config.yaml` 不存在，服务按环境变量运行并记录警告；管理员保存设置后创建该文件。完整字段与语义见[运行配置](backend/configuration.md)。

### Compose 数据与配置持久化

| 卷 | 挂载点 | 内容 |
| :--- | :--- | :--- |
| `offerpilot_pgdata` | `db:/var/lib/postgresql/data` | 数据库数据 |
| `offerpilot_config` | `backend:/data` | 管理员保存的运行配置文件，权限 `0600` |

`docker compose down` 保留两个卷；`docker compose down -v` 会删除数据库与运行配置。

#### 备份

```bash
docker compose exec -T db pg_dump -U postgres -d offerpilot -Fc \
  > "offerpilot-$(date +%F).dump"
docker compose exec -T backend tar czf - -C /data . \
  > "offerpilot-config-$(date +%F).tar.gz"
```

#### 恢复

```bash
docker compose exec -T backend tar xzf - -C /data < offerpilot-config-<date>.tar.gz
docker compose stop backend frontend
docker compose exec -T db pg_restore -U postgres -d offerpilot --clean --if-exists \
  < offerpilot-<date>.dump
docker compose start backend frontend
```

### Compose 升级与回滚

修改 `.env` 中的 `OFFERPILOT_IMAGE_TAG` 后执行：

```bash
docker compose pull
docker compose up -d
```

`migrate`、种子与 `db-role` 会再次执行，已应用的迁移与已有数据不会重复写入。升级期间后端短暂停止；正在执行的 Agent 运行会被标记为中断，重启后不会继续。仓库中的 `backend/db/dev/roles.sql` 有变更时，执行 `docker compose up -d --force-recreate db-role` 重新应用授权。

回滚时将 `OFFERPILOT_IMAGE_TAG` 改回旧版本并重复上述命令。数据库迁移只追加、不回退，回滚应用镜像前须确认旧版本兼容当前数据库结构。

## 故障排查

| 现象 | 检查 |
| :--- | :--- |
| `migrate` 退出非 0 | `docker compose logs migrate`；核对 `POSTGRES_PASSWORD` 与磁盘空间 |
| `db-role` 退出非 0 | `docker compose logs db-role`；确认 `backend/db/dev/roles.sql` 挂载存在 |
| `backend` 反复重启 | `docker compose logs backend`；核对应用角色口令、数据库连接与 `OFFERPILOT_PUBLIC_ORIGIN` |
| 单容器启动时数据库连接失败 | `docker logs offerpilot`；核对 `OFFERPILOT_DATABASE_URL`、URL 转义、`sslmode` 与数据库编码 |
| 单容器管理员创建失败 | 检查 `admin@example.com` 是否已被普通账户占用；用 `OFFERPILOT_ADMIN_EMAIL` 指定其他邮箱 |
| 单容器后端或 Nginx 停止 | `docker exec offerpilot supervisorctl status`；`docker logs offerpilot` |
| Compose 登录后立即失效 | 通过 HTTPS 访问；`OFFERPILOT_COOKIE_SECURE=true` 时 HTTP 下浏览器不会回传 Cookie |
| 单容器登录后立即失效 | `OFFERPILOT_PUBLIC_ORIGIN` 的协议与实际访问地址不一致；HTTPS 访问时使用 `https://` 来源 |
| `403 csrf_origin_rejected` | `OFFERPILOT_PUBLIC_ORIGIN` 与浏览器地址不一致，或反向代理未转发 `Host`、`X-Forwarded-Proto` |
| 登录限流提前触发 | 反向代理未把客户端地址写入 `X-Forwarded-For` |
| 502 Bad Gateway | 查看后端健康状态；`docker compose ps` 或 `docker exec offerpilot supervisorctl status` |
| Agent 分析 504 或前端超时 | 宿主机反向代理与前端 Nginx 的超时均需至少 450 秒 |
| 拉取镜像被拒绝 | 登录 GHCR 或把包设为公开 |

## 相关文档

- [本地安装与配置](getting-started.md)：开发环境与测试库准备。
- [后端说明](../backend/README.md)：完整环境变量与接口边界。
- [运行配置](backend/configuration.md)：配置文件的字段、优先级与热更新语义。
- [前端开发与联调指南](frontend/development.md)：Agent 超时与反向代理要求。