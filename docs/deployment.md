# Docker 部署

本文说明两种部署方式。单容器镜像适合已有 PostgreSQL 的用户，一条 `docker run` 完成初始化与启动；Docker Compose 方式由 Compose 管理 PostgreSQL、Redis、应用容器与来源读取容器，应用容器内含前端、后端与初始化逻辑。两种方式都由宿主机已有的反向代理负责域名与 TLS。

## 单容器快速部署

单容器镜像 `ghcr.io/lotterycamp/offerpilot-app` 内含前端 Nginx、后端与数据库初始化逻辑，连接外部 PostgreSQL。

```mermaid
flowchart LR
    Browser[浏览器] --> Proxy[宿主机反向代理<br/>可选 TLS 终止]
    Proxy --> App[offerpilot-app<br/>Nginx + FastAPI + RQ worker + 来源读取]
    App --> DB[(外部 PostgreSQL)]
    App -.可选.-> Redis[(外部 Redis)]
```

### 前置条件

| 组件 | 要求 |
| :--- | :--- |
| Docker | Docker Engine 24 及以上 |
| PostgreSQL | 16，数据库编码 UTF8 |
| 数据库账户 | 数据库所有者，具有 `CREATEROLE`；容器用它执行迁移并创建 `offerpilot_app` 角色 |
| Redis | 可选，Redis 7 及以上；按需发现、定时巡检与后台刷新使用队列 |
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
  --shm-size=512m \
  -e OFFERPILOT_DATABASE_URL="postgresql://offerpilot_owner:<数据库口令>@postgres-host:5432/offerpilot" \
  -e OFFERPILOT_REDIS_URL="redis://redis-host:6379/0" \
  -e OFFERPILOT_PUBLIC_ORIGIN="http://localhost:8080" \
  ghcr.io/lotterycamp/offerpilot-app:latest
```

- `OFFERPILOT_DATABASE_URL` 是所有者连接串，口令需按 URL 规则转义。容器只在初始化阶段使用它，应用运行使用生成的 `offerpilot_app` 角色。
- `OFFERPILOT_REDIS_URL` 是队列连接串，默认 `redis://localhost:6379/0`。容器内没有 Redis 服务，需要连接外部 Redis；未连接时来源发现接口返回 `503 discovery_queue_unavailable`，手动读取、分析与其他功能正常。
- `OFFERPILOT_OFFICIAL_INDEX_URL` 是中心官方站点索引 JSON 地址，可留空；设置后定时巡检与管理员手动同步都会读取该地址。
- `OFFERPILOT_PUBLIC_ORIGIN` 必须与浏览器地址的协议、域名、端口完全一致，不能带路径。
- `OFFERPILOT_COOKIE_SECURE` 由容器根据来源自动设置：`https://` 为 `true`，`http://` 为 `false`。
- 镜像内置 Chromium，来源读取在应用进程内执行；`--shm-size=512m` 为浏览器提供共享内存。
- `/data` 保存应用角色口令、首次启动生成的运行配置、管理员界面保存的修改与材料导出件；数据库数据在外部 PostgreSQL。删除该卷会生成新的应用角色口令，下次启动时重置 `offerpilot_app` 的口令，已有数据库数据不受影响，已导出的材料文件随之丢失。
- 端口只绑定 `127.0.0.1`。公网访问由宿主机反向代理转发到该端口，配置见下文 Compose 首次部署的步骤 5。

容器启动时依次执行：

1. 等待 PostgreSQL 可连接。
2. 执行 `db/migrate.py migrate` 与 `seed`。
3. 执行 `db/dev/roles.sql`，创建或更新 `offerpilot_app` 角色并授权。
4. 若 `/data/config.yaml` 不存在，根据环境变量生成运行配置文件。
5. 若不存在管理员账户，创建首个管理员。
6. 启动后端、RQ worker 与前端 Nginx。

首个管理员的创建结果输出到容器日志。未设置 `OFFERPILOT_ADMIN_PASSWORD` 时，容器生成随机初始密码并输出到日志；显式设置时，日志只显示管理员邮箱，不显示密码。

```bash
docker logs offerpilot
```

自动生成的初始密码只显示一次，登录后应立即修改。该步骤只在没有管理员时执行，重建容器不会重复创建。可用以下环境变量指定初始账户：

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `OFFERPILOT_ADMIN_EMAIL` | `admin@example.com` | 首个管理员邮箱 |
| `OFFERPILOT_ADMIN_NAME` | `Admin` | 显示名 |
| `OFFERPILOT_ADMIN_PASSWORD` | 随机生成 | 初始密码；未设置时随机生成并输出到日志，显式设置时不输出 |

### 环境变量

| 变量 | 必需 | 说明 |
| :--- | :--- | :--- |
| `OFFERPILOT_DATABASE_URL` | 是 | PostgreSQL 所有者连接串 |
| `OFFERPILOT_PUBLIC_ORIGIN` | 否 | 默认 `http://localhost:8080` |

环境变量只提供启动阶段必需的配置。模型、时区、会话有效期、登录限流与来源发现在运行配置文件中设置。材料导出目录固定为 `/data/material_exports`，头像目录固定为 `/data/avatars`，推荐信电子文档目录固定为 `/data/fact_documents`，均位于 `/data` 数据卷内。

### 运行配置文件

容器首次启动时，若 `/data/config.yaml` 不存在，会生成一份包含模型、会话、登录限流与时区默认值的配置文件，权限 `0600`。文件已存在时跳过生成，容器重启与升级不会覆盖已有配置。

模型、时区、会话有效期、登录限流与来源发现在 `/data/config.yaml` 中配置，来源发现的默认值来自代码与环境变量。通过管理员界面保存或直接编辑该文件均可修改，改动约 1 秒内热更新。`OFFERPILOT_COOKIE_SECURE` 由 `OFFERPILOT_PUBLIC_ORIGIN` 推导，不写入文件。删除该文件并重启容器会重新生成默认配置。模型服务留空时 Agent 分析返回 `MODEL_ERROR`，搜索服务未配置时发现运行只使用官方站点爬虫，其余接口正常工作。

首次启动前可以把准备好的 `config.yaml` 放入数据卷，容器会直接使用该文件并跳过生成。文件格式与字段约束见[运行配置](backend/configuration.md)。

```bash
docker volume create offerpilot-data
docker run --rm \
  -v offerpilot-data:/data \
  -v "$PWD/config.yaml:/config.yaml:ro" \
  --entrypoint sh ghcr.io/lotterycamp/offerpilot-app:latest \
  -c 'cp /config.yaml /data/config.yaml'
```

之后按上面的 `docker run` 命令启动。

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
  --shm-size=512m \
  -e OFFERPILOT_DATABASE_URL="postgresql://offerpilot_owner:<数据库口令>@postgres-host:5432/offerpilot" \
  -e OFFERPILOT_PUBLIC_ORIGIN="https://offerpilot.example.com" \
  ghcr.io/lotterycamp/offerpilot-app:v0.2.0
```

容器重新执行迁移与授权，`/data` 与外部数据库保留。`latest` 跟随最近一次 `v*` 发布，生产环境应固定版本标签。

## Compose 部署

Compose 方式使用与单容器相同的 `offerpilot-app` 镜像，并额外启动 PostgreSQL 16、Redis 7 与来源读取容器。用户需配置数据库口令与来源读取服务鉴权令牌；应用角色口令与首个管理员密码由应用容器生成。

### 架构

```mermaid
flowchart LR
    Browser[浏览器] --> Proxy[宿主机反向代理<br/>TLS 终止]
    Proxy --> App[app<br/>Nginx + FastAPI + RQ worker]
    App --> DB[(db<br/>PostgreSQL 16)]
    App --> Redis[(redis<br/>Redis 7)]
    App --> Reader[reader<br/>来源读取服务]
    Reader --> Web[公开网页与 PDF]
```

- `app` 对外只绑定 `127.0.0.1:8080`，由宿主机反向代理转发公网流量。
- `db` 与 `redis` 不向宿主机暴露端口，只在内部网络供 `app` 访问。
- `reader` 使用同一镜像，覆盖入口后只运行来源读取服务，监听 8100，不连接数据库，也不向宿主机暴露端口；它通过 `reader` 网络访问公开网页与 PDF，应用通过 `http://reader:8100` 调用。
- 应用容器启动时执行数据库迁移、参考数据种子、应用角色配置与首个管理员创建，然后启动前端 Nginx 与后端。
- 数据库数据保存在命名卷 `offerpilot_pgdata`，应用角色口令、运行配置与材料导出件保存在命名卷 `offerpilot_data`。

### Compose 前置条件

| 组件 | 要求 |
| :--- | :--- |
| 服务器 | Linux，可访问 GHCR 与模型服务地址 |
| Docker | Docker Engine 24 及以上 |
| Compose | Docker Compose v2.24 及以上 |
| 域名 | 已解析到服务器，宿主机反向代理持有有效证书 |
| 镜像仓库 | 能拉取 `ghcr.io/lotterycamp/offerpilot-app`；私有包需先 `docker login ghcr.io` |
| PostgreSQL 镜像 | 能拉取 `postgres:16`；服务器无法访问 Docker Hub 时，改用可访问的镜像地址或配置镜像加速 |
| Redis 镜像 | 能拉取 `redis:7-alpine`；不可访问 Docker Hub 时同样改用可访问的镜像地址 |

镜像只构建 `linux/amd64`。其他架构需要在 `docker-publish.yml` 中增加 `platforms` 并重新发布。

### 部署文件

下表列出两种部署方式涉及的文件。

| 文件 | 用途 |
| :--- | :--- |
| `compose.yaml` | Compose 服务、网络、数据卷与健康检查 |
| `compose.env.example` | Compose 环境变量模板 |
| `Dockerfile` | 单容器镜像：前端构建、后端、Chromium 与运行时进程管理 |
| `deploy/entrypoint.sh` | 单容器初始化：迁移、应用角色、运行配置与首个管理员 |
| `deploy/seed_config.py` | 首次启动时依据环境变量生成运行配置文件 |
| `deploy/nginx.conf` | 单容器内的 SPA 回退、`/api` 转发、Agent 分析超时与助手 SSE 配置 |
| `deploy/nginx-main.conf` | 单容器 Nginx 主配置与日志输出 |
| `deploy/supervisord.conf` | 单容器后端与 Nginx 进程管理 |
| `.dockerignore` | 单容器构建上下文 |
| `.github/workflows/docker-publish.yml` | 推送 `v*` 标签时构建并推送 app、backend 与 frontend 镜像 |
| `backend/db/dev/roles.sql` | 应用角色与授权；构建进应用镜像，启动时注入生成的应用角色口令 |

### Compose 首次部署

#### 1. 获取部署文件

```bash
git clone https://github.com/LotteryCamp/OfferPilot.git
cd OfferPilot
```

服务器只需要 `compose.yaml` 与 `compose.env.example`；完整仓库便于核对版本与后续升级。

#### 2. 配置环境变量

```bash
cp compose.env.example .env
chmod 600 .env
```

编辑 `.env`，至少填写以下内容：

| 变量 | 说明 |
| :--- | :--- |
| `OFFERPILOT_PUBLIC_ORIGIN` | 浏览器实际访问的来源，例如 `https://offerpilot.example.com`；协议、域名、端口必须完全一致，不能带路径 |
| `POSTGRES_PASSWORD` | PostgreSQL 所有者口令 |
| `OFFERPILOT_SOURCE_READER_TOKEN` | 应用与来源读取容器之间的共享鉴权令牌 |

以下变量可选：

| 变量 | 说明 |
| :--- | :--- |
| `OFFERPILOT_ADMIN_EMAIL` | 首个管理员邮箱，默认 `admin@example.com` |
| `OFFERPILOT_ADMIN_NAME` | 显示名，默认 `Admin` |
| `OFFERPILOT_ADMIN_PASSWORD` | 初始密码；留空时自动生成并输出到日志，显式设置时不输出 |
| `OFFERPILOT_OFFICIAL_INDEX_URL` | 中心官方站点索引 JSON 地址；留空时只使用管理员登记的本地站点 |

模型、时区、会话、登录限流与来源发现通过管理员界面或 `/data/config.yaml` 配置，不写入 `.env`。搜索服务密钥也可以由 `OFFERPILOT_BOCHA_API_KEY`、`OFFERPILOT_SERPER_API_KEY` 环境变量提供。

`POSTGRES_PASSWORD` 会作为连接串的一部分使用，须为 URL 安全字符。`OFFERPILOT_SOURCE_READER_TOKEN` 用于内部鉴权。生成方式：

```bash
openssl rand -hex 24
```

`OFFERPILOT_FRONTEND_PORT` 默认 `8080`，仅在宿主机反向代理使用其他端口时修改。

`compose.yaml` 中 `app` 服务的镜像标签默认是 `latest`，生产环境应改为具体版本标签，例如 `ghcr.io/lotterycamp/offerpilot-app:v0.2.0`。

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

查看状态：

```bash
docker compose ps
```

`db`、`reader` 与 `app` 显示 `healthy`、`redis` 显示 `running` 时部署完成。首次启动需要执行迁移、应用角色配置与管理员创建，应用容器的健康检查在初始化完成后才会通过。初始化失败时查看日志：

```bash
docker compose logs app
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

    location ~ ^/api/v1/chat/ {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_read_timeout 600s;
        proxy_send_timeout 600s;
    }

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
- 单容器与 Compose 的应用 Nginx 均已为 `/api/v1/matters/<id>/agent-runs` 单独设置 450 秒超时，其他 API 为 60 秒。
- Pilot 助手使用 SSE 流式返回。`/api/v1/chat/` 须关闭响应缓冲并设置至少 600 秒的读写超时，同时发送 `Connection: ""`。单容器与 Compose 的应用 Nginx 以及宿主机反向代理都需包含该规则。

#### 6. 获取首个管理员

容器首次启动时自动创建管理员。未设置 `OFFERPILOT_ADMIN_PASSWORD` 时，密码随机生成并输出一次：

```bash
docker compose logs app
```

默认邮箱为 `admin@example.com`。也可在 `.env` 中设置 `OFFERPILOT_ADMIN_EMAIL`、`OFFERPILOT_ADMIN_NAME` 与 `OFFERPILOT_ADMIN_PASSWORD`；显式设置密码时，日志只显示邮箱。该步骤只在没有管理员时执行，重建容器不会重复创建。

### Compose 环境变量

应用容器启动时设置以下值：

| 变量 | 值 | 说明 |
| :--- | :--- | :--- |
| `OFFERPILOT_HOST` | `0.0.0.0` | 容器内监听地址 |
| `OFFERPILOT_PORT` | `8000` | 容器内监听端口 |
| `OFFERPILOT_ALLOWED_ORIGINS` | 同 `OFFERPILOT_PUBLIC_ORIGIN` | 状态变更请求的来源校验 |
| `OFFERPILOT_COOKIE_SECURE` | 由 `OFFERPILOT_PUBLIC_ORIGIN` 推导 | HTTPS 为 `true`，HTTP 为 `false` |
| `OFFERPILOT_CONFIG_FILE` | `/data/config.yaml` | 运行配置文件；首次启动生成，管理员界面写入修改 |
| `OFFERPILOT_REDIS_URL` | `redis://redis:6379/0` | 发现、巡检与刷新任务的队列连接 |
| `OFFERPILOT_OFFICIAL_INDEX_URL` | 由 `.env` 提供，可留空 | 中心官方站点索引 JSON 地址；留空时禁用中心索引同步 |
| `OFFERPILOT_MATERIAL_EXPORT_DIR` | `/data/material_exports` | 材料导出件存储目录，位于 `offerpilot_data` 卷 |
| `OFFERPILOT_AVATAR_DIR` | `/data/avatars` | 账户头像存储目录，位于 `offerpilot_data` 卷 |
| `OFFERPILOT_FACT_DOCUMENT_DIR` | `/data/fact_documents` | 推荐信电子文档存储目录，位于 `offerpilot_data` 卷 |
| `OFFERPILOT_SOURCE_READER_URL` | `http://reader:8100` | 来源读取服务地址 |
| `OFFERPILOT_SOURCE_READER_TOKEN` | 同 `.env` | 来源读取服务鉴权令牌 |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | 只信任容器内 Nginx 转发的代理头 |

`reader` 服务使用同一镜像，入口覆盖为 `python -m backend.sources.service`，设置 `OFFERPILOT_SOURCE_READER_HOST=0.0.0.0`、`OFFERPILOT_SOURCE_READER_PORT=8100` 与相同令牌，`shm_size` 为 512 MiB。它只加入 `reader` 网络，访问公开网页与 PDF；应用加入 `reader` 网络后通过服务名调用。读取服务每个进程最多同时渲染 2 个来源，超出等待时间返回可重试的 `reader_busy`。

应用容器首次启动时，若 `/data/config.yaml` 不存在，会生成一份包含默认值的配置文件。模型、时区、会话、登录限流与来源发现配置只在文件中配置；通过管理员账户的 `PATCH /api/v1/admin/settings` 或直接编辑该文件修改，均支持热更新。完整字段与语义见[运行配置](backend/configuration.md)。材料导出目录固定为 `/data/material_exports`，头像目录固定为 `/data/avatars`，推荐信电子文档目录固定为 `/data/fact_documents`，三者均位于 `offerpilot_data` 卷，不在运行配置文件中配置。搜索服务密钥可以通过 `PATCH /api/v1/admin/settings` 写入配置文件，也可以由 `OFFERPILOT_BOCHA_API_KEY` 与 `OFFERPILOT_SERPER_API_KEY` 环境变量提供。

首次启动前可将准备好的 `config.yaml` 写入数据卷：

```bash
docker compose run --rm --no-deps \
  --entrypoint sh \
  -v "$PWD/config.yaml:/config.yaml:ro" \
  app -c 'cp /config.yaml /data/config.yaml'
```

之后执行 `docker compose up -d`。

### Compose 数据与配置持久化

| 卷 | 挂载点 | 内容 |
| :--- | :--- | :--- |
| `offerpilot_pgdata` | `db:/var/lib/postgresql/data` | 数据库数据 |
| `offerpilot_data` | `app:/data` | 应用角色口令、首次启动生成的运行配置、管理员保存的修改、`material_exports/` 下的材料导出件、`avatars/` 下的账户头像与 `fact_documents/` 下的推荐信电子文档，配置文件权限 `0600` |

`docker compose down` 保留两个卷；`docker compose down -v` 会删除数据库、应用角色口令、运行配置、材料导出件、账户头像与推荐信电子文档。

#### 备份

```bash
docker compose exec -T db pg_dump -U offerpilot_owner -d offerpilot -Fc \
  > "offerpilot-$(date +%F).dump"
docker compose exec -T app tar czf - -C /data . \
  > "offerpilot-config-$(date +%F).tar.gz"
```

#### 恢复

```bash
docker compose exec -T app tar xzf - -C /data < offerpilot-config-<date>.tar.gz
docker compose stop app
docker compose exec -T db pg_restore -U offerpilot_owner -d offerpilot --clean --if-exists \
  < offerpilot-<date>.dump
docker compose start app
```

### Compose 升级与回滚

将 `compose.yaml` 中 `app` 服务的 `image` 标签改为目标版本后执行：

```bash
docker compose pull
docker compose up -d
```

应用容器会再次执行迁移、种子、应用角色配置与管理员检查，已应用的迁移与已有数据不会重复写入。升级期间应用短暂停止；正在执行的 Agent 运行会被标记为中断，重启后不会继续。

回滚时将 `image` 标签改回旧版本并重复上述命令。数据库迁移只追加、不回退，回滚应用镜像前须确认旧版本兼容当前数据库结构。

## 故障排查

| 现象 | 检查 |
| :--- | :--- |
| `db` 不健康 | `docker compose logs db`；核对 `POSTGRES_PASSWORD` 与磁盘空间 |
| `reader` 不健康 | `docker compose logs reader`；核对 `OFFERPILOT_SOURCE_READER_TOKEN` 与磁盘空间 |
| 来源读取返回 `reader_unavailable` | `docker compose ps` 与 `docker compose logs reader`；确认 `app` 与 `reader` 的令牌一致 |
| 来源读取返回 `reader_busy` | 同时渲染的来源超过 2 个，稍后重试 |
| 来源读取返回 `blocked_by_site` | 目标站点要求验证码或安全验证，需人工核对 |
| `app` 反复重启或 `unhealthy` | `docker compose logs app`；核对 `POSTGRES_PASSWORD`、`OFFERPILOT_PUBLIC_ORIGIN`、数据库连接与磁盘空间 |
| 单容器启动时数据库连接失败 | `docker logs offerpilot`；核对 `OFFERPILOT_DATABASE_URL`、URL 转义、`sslmode` 与数据库编码 |
| 单容器管理员创建失败 | 检查 `admin@example.com` 是否已被普通账户占用；用 `OFFERPILOT_ADMIN_EMAIL` 指定其他邮箱 |
| 单容器后端或 Nginx 停止 | `docker exec offerpilot supervisorctl status`；`docker logs offerpilot` |
| Compose 登录后立即失效 | 通过 HTTPS 访问；`OFFERPILOT_COOKIE_SECURE` 由 `OFFERPILOT_PUBLIC_ORIGIN` 推导，HTTP 下浏览器不会回传 Secure Cookie |
| 单容器登录后立即失效 | `OFFERPILOT_PUBLIC_ORIGIN` 的协议与实际访问地址不一致；HTTPS 访问时使用 `https://` 来源 |
| `403 csrf_origin_rejected` | `OFFERPILOT_PUBLIC_ORIGIN` 与浏览器地址不一致，或反向代理未转发 `Host`、`X-Forwarded-Proto` |
| 登录限流提前触发 | 反向代理未把客户端地址写入 `X-Forwarded-For` |
| 502 Bad Gateway | `docker compose ps` 或 `docker compose exec app supervisorctl status`；查看应用容器日志 |
| Agent 分析 504 或前端超时 | 宿主机反向代理与前端 Nginx 的超时均需至少 450 秒 |
| 助手回复一次性出现或中途断开 | 反向代理未对 `/api/v1/chat/` 关闭缓冲，或读写超时短于 600 秒 |
| 来源发现返回 `503 discovery_queue_unavailable` | `docker compose ps` 检查 `redis`；单容器部署检查 `OFFERPILOT_REDIS_URL` 与外部 Redis 连通性 |
| 发现运行长期停留在 `queued` | `docker compose exec app supervisorctl status` 检查 `worker`；查看应用容器日志 |
| 拉取镜像被拒绝 | 登录 GHCR 或把包设为公开 |

## 相关文档

- [本地安装与配置](getting-started.md)：开发环境与测试库准备。
- [后端说明](../backend/README.md)：完整环境变量与接口边界。
- [运行配置](backend/configuration.md)：配置文件的字段、优先级与热更新语义。
- [前端开发与联调指南](frontend/development.md)：Agent 超时与反向代理要求。