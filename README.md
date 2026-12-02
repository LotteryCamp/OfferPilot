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
- 🌈 MIT 开源，可自托管

## Installation

本地开发环境的依赖、数据库初始化、环境变量与启动命令见[本地安装与配置](docs/getting-started.md)。

### Deploy with Docker in one step

准备一个可访问的 PostgreSQL 16 数据库。所有者账户需要 `CREATEROLE` 权限，容器用它创建受行级安全约束的应用角色：

```sql
CREATE USER offerpilot_owner WITH PASSWORD '<数据库口令>';
CREATE DATABASE offerpilot OWNER offerpilot_owner;
ALTER USER offerpilot_owner CREATEROLE;
```

然后在任意安装 Docker 的机器上执行：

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

容器会等待数据库、执行迁移与种子、配置应用角色、创建首个管理员，然后启动前端与后端。管理员邮箱和初始密码在 `docker logs offerpilot` 中，浏览器打开 `http://localhost:8080` 登录。模型服务可通过 `OFFERPILOT_MODEL_*` 环境变量或登录后的管理员界面配置。

公网部署将 `OFFERPILOT_PUBLIC_ORIGIN` 改为 `https://offerpilot.example.com`，并由宿主机反向代理转发到 `127.0.0.1:8080`。完整环境变量、反向代理与升级方式见[Docker 部署](docs/deployment.md)。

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
