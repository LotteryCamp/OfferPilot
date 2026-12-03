<p align="center">
  <img src="assets/logo.png" alt="Logo of OfferPilot" width="192px">
</p>

<h1 align="center"> OfferPilot </h1>

<p align="center">
	简单易用的大学生 Agent 事务工作台
	<br/>
	一个平台管理个人升学信息，高效助力进步
</p>

<div align="center">

  [![GitHub Repo stars](https://img.shields.io/github/stars/LotteryCamp/OfferPilot?style=for-the-badge)](https://github.com/LotteryCamp/OfferPilot) [![Coveralls](https://img.shields.io/coverallsCoverage/github/LotteryCamp/OfferPilot?branch=main&style=for-the-badge)](https://coveralls.io/github/LotteryCamp/OfferPilot?branch=main) ![GitHub License](https://img.shields.io/github/license/LotteryCamp/OfferPilot?style=for-the-badge)

</div>

## Highlights

- 🐍 Python 驱动的网络服务和 Agent 框架，提供高效性能
- 🖥️ Vue 3 + TypeScript 构建的现代用户界面，提升工作效率
- 📁 常用信息收归到一处，随时调用
- 🛡️ 信息分层受控传输，隐私优先，保护个人信息安全
- 🐳 可自托管，Docker 部署方便快捷
- 🌈 MIT 开源，自由审计与修改

## Installation

我们推荐使用 Docker Compose 部署 OfferPilot，可参考 [Docker 部署](docs/deployment.md)

### Docker Compose

使用 [compose.yaml](compose.yaml) 模板创建 `docker-compose.yml` 文件。

在 YAML 同目录下使用环境变量模板 [compose.env.example](compose.env.example) 创建 `.env` 文件。

`POSTGRES_PASSWORD` 可用 `openssl rand -hex 24` 生成。

启动服务：

```bash
docker compose up -d
```

首次启动会在应用容器内生成运行配置文件，并完成数据库迁移、应用角色配置与初始管理员创建。查看管理员邮箱与随机密码：

```bash
docker compose logs app
```

浏览器打开 `OFFERPILOT_PUBLIC_ORIGIN`。初始密码只显示一次，登录后立即修改。需要指定管理员时，在 `.env` 中设置 `OFFERPILOT_ADMIN_EMAIL`、`OFFERPILOT_ADMIN_NAME` 与 `OFFERPILOT_ADMIN_PASSWORD`；显式设置密码时日志只显示邮箱。模型、时区、会话与登录限流在登录后通过管理员界面或 `/data/config.yaml` 修改。

完整环境变量、反向代理与升级方式见 [Docker 部署](docs/deployment.md)。

### Docker

先生成数据库口令：

```bash
export OFFERPILOT_DB_PASSWORD="$(openssl rand -hex 24)"
```

创建应用与 PostgreSQL 共用的 Docker 网络：

```bash
docker network create offerpilot-net
```

启动 PostgreSQL 16：

```bash
docker run -d \
  --name offerpilot-db \
  --restart unless-stopped \
  --network offerpilot-net \
  --shm-size=256m \
  -e POSTGRES_USER=offerpilot_owner \
  -e POSTGRES_PASSWORD="$OFFERPILOT_DB_PASSWORD" \
  -e POSTGRES_DB=offerpilot \
  -v offerpilot-pgdata:/var/lib/postgresql/data \
  postgres:16
```

启动 OfferPilot：

```bash
docker run -d \
  --name offerpilot \
  --restart unless-stopped \
  --network offerpilot-net \
  -p 127.0.0.1:8080:8080 \
  -v offerpilot-data:/data \
  -e OFFERPILOT_DATABASE_URL="postgresql://offerpilot_owner:${OFFERPILOT_DB_PASSWORD}@offerpilot-db:5432/offerpilot" \
  -e OFFERPILOT_PUBLIC_ORIGIN="http://localhost:8080" \
  ghcr.io/lotterycamp/offerpilot-app:latest
```

容器会等待数据库、执行迁移与种子、配置应用角色、创建初始管理员，然后启动前端与后端。PostgreSQL 容器的用户 `offerpilot_owner` 是数据库所有者；应用运行时使用容器创建的 `offerpilot_app` 角色。

初始管理员创建结果通过日志查看，默认邮箱为 `admin@example.com`，密码随机生成并输出一次：

```bash
docker logs offerpilot
```

也可以在上面的应用 `docker run` 中加入以下环境变量，指定初始账户。显式设置密码时，日志只显示邮箱，不显示密码：

```bash
-e OFFERPILOT_ADMIN_EMAIL=you@example.com \
-e OFFERPILOT_ADMIN_PASSWORD='<初始密码>' \
```

创建完成后，浏览器打开上面配置的 `OFFERPILOT_PUBLIC_ORIGIN`（默认 `http://localhost:8080`）登录。模型、时区、会话与登录限流通过登录后的管理员界面或 `/data/config.yaml` 配置。

### 使用已有 PostgreSQL

如果已有 PostgreSQL 16，以数据库管理员执行：

```sql
CREATE USER offerpilot_owner WITH PASSWORD '<数据库口令>';
CREATE DATABASE offerpilot OWNER offerpilot_owner;
ALTER USER offerpilot_owner CREATEROLE;
```

然后把应用容器连接到该数据库。所有者账户需要 `CREATEROLE` 权限，容器用它创建受行级安全约束的 `offerpilot_app` 角色：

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

公网部署将 `OFFERPILOT_PUBLIC_ORIGIN` 改为 `https://offerpilot.example.com`，并由宿主机反向代理转发到 `127.0.0.1:8080`。完整环境变量、反向代理与升级方式见[Docker 部署](docs/deployment.md)。

本地开发环境的依赖、数据库初始化、环境变量与启动命令见[本地安装与配置](docs/getting-started.md)。

## For Developers

有关如何使用代码库、设置本地开发环境和贡献更改的信息，请查阅文档和 [Contributing](CONTRIBUTING.md)。

鉴于本项目的课程性质，当前不接受来自 LotteryCamp（鹦伟达）组织外的 PR。如有不便，敬请谅解。

## Contributors

我们非常重视你的参与！🥰

[![OfferPilot's Contributors](https://contrib.rocks/image?repo=LotteryCamp/OfferPilot)](https://github.com/LotteryCamp/OfferPilot/graphs/contributors)

## Security

本项目处于积极开发状态。我们主要为最新版本提供支持，因此我们推荐用户保持软件更新。

如你发现本项目存在安全问题，请通过 [GitHub's Security Advisory](https://github.com/LotteryCamp/OfferPilot/security/advisories/new) 报告问题，我们将努力处理你的报告。

向各位安全研究员致敬！🫡

## License

OfferPilot is licensed under the MIT License. Please see [LICENSE](LICENSE) for detail.

Copyright (c) 2026 LotteryCamp.
