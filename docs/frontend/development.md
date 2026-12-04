# OfferPilot 个人事项前端

Vue 3 + TypeScript + Vite 应用，提供注册、登录、个人设置与会话状态，以及个人事项列表、新建表单、事项工作区、概览及来源/条件、计划、正式任务的统一入口。界面采用中文、紫色主题与左侧导航。

## 安装与运行

需要 Node.js 24 LTS 和 npm 11。进入仓库的 `frontend/` 目录后执行：

```powershell
npm ci
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
npm run dev
```

打开终端输出的 `http://127.0.0.1:5173`。`.env.local` 仅保存可公开的前端配置。模型密钥和身份凭据由后端管理。未连接账户服务时，受保护页面提示无法确认登录状态并提供重试及登录入口；注册和登录表单可以填写及校验。业务页面仅在服务端确认会话有效后挂载。

## 检查与构建

```powershell
npm run lint
npm run format:check
npm run type-check
npm run test:unit
npm run test:unit:coverage
npm run build
npm run preview
```

覆盖率统计 `src` 下的 TypeScript 与 Vue 源码，报告写入 `coverage/`，终端输出未覆盖行。Frontend CI 使用 `npm run test:unit:coverage`，产出 `frontend/coverage/lcov.info` 并保存为 LCOV artifact。

`.github/workflows/ci.yml` 是统一 CI 入口。推送 `main` 或提交拉取请求时，如果改动涉及 `frontend/**`、`backend/**` 或 `.github/workflows/**`，就通过 `workflow_call` 同时调用前后端检查；也支持 `workflow_dispatch` 手动运行。后端作业产出 `backend/lcov.info` 并保存为 LCOV artifact。两端检查都通过后，`Combined coverage` 作业下载两份报告，将来源路径统一到仓库根目录，再一次性上传到 Coveralls，与 `main` 比较。

统一上报修复合入后，需先等待 `main` 生成首份包含前后端数据的完整覆盖率基线，再让 #85 同步 `main` 并重跑检查，核对相同统计范围下的覆盖率变化。

纯逻辑测试检查表单、路由和状态语义。浏览器检查使用实际运行的前端，不拦截请求、不替换业务响应：

```powershell
npx playwright install chromium
npm run test:e2e
```

Windows 已安装 Edge 时也可使用现有浏览器：`$env:PLAYWRIGHT_CHANNEL='msedge'`，然后执行 `npm run test:e2e`。

默认浏览器检查覆盖未接通状态下的受保护路由、会话检查失败和认证表单。连接测试后端后，通过下方独立命令复测真实认证、账号切换、同源标签页会话变化、创建和重读。短会话到期用例须使用显式配置短有效期的独立测试后端，并设置 `OFFERPILOT_SHORT_SESSION_TEST=1`；常规测试使用实际默认会话配置。

## 本地真实事项联调

使用与当前前端配套的后端 API 和独立 PostgreSQL 测试库，应用全部数据库迁移（当前截至 `0031_user_avatar.sql`）。在前端 `.env.local` 配置如下，并重启开发服务器。

```dotenv
API_PROXY_TARGET=http://127.0.0.1:8000
```

开发代理会改写 `Host`。启动后端前，将实际使用的前端来源加入 `OFFERPILOT_ALLOWED_ORIGINS`，例如 `OFFERPILOT_ALLOWED_ORIGINS=http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:5174`。其中 `http://127.0.0.1:5174` 用于下方的浏览器验收。

开发服务器同源转发 `/api`。注册成功自动登录，已注册用户在 `/login` 登录，个人设置位于 `/settings` 的独立设置布局；管理员在设置侧栏“管理”分组管理用户、模型、搜索与抓取和官方站点。业务接口由同源 `offerpilot_session` Cookie 维持会话；开发和生产使用同一共享客户端。事项界面使用 `/api/v1/matters` 的真实请求，按服务端返回的 UUID 跳转；概览和浏览器刷新都会重读同一事项。超时或响应无法核验时保留表单并提示先核对列表。

在可写的隔离测试库上执行浏览器验收。用例自行注册独立测试账户，创建测试事项并保留在测试库中供复查。

```powershell
$env:API_PROXY_TARGET = 'http://127.0.0.1:8000'
$env:PLAYWRIGHT_CHANNEL = 'chrome'
npm run test:matters:live
```

已有 Playwright Chromium 时可省略 `PLAYWRIGHT_CHANNEL`。此命令另启动 5174 端口的开发服务器，核对 POST `201`、列表 `200` 含同一 UUID、从列表点入详情 `200`，以及刷新再次返回相同 UUID。测试结果与失败追踪保存在 `test-results/matters-live/`。

## 团队共享客户端接入

1. 事项、来源和候选计划共用 `src/shared/http.ts` 的 Axios 客户端。它满足 `src/modules/matters/api.ts` 中 `SharedHttpClient`，返回 `{ data: T }`，支持读取取消与超时。各业务模块保留自己的响应校验和错误展示。
2. 共享客户端的 `baseURL` 使用后端真实前缀 `/api/v1`；事项适配器请求相对路径 `/matters`，不得重复拼接前缀。
3. `src/app/integrations.ts` 通过 `createMattersApi(http)` 接入事项适配器。受保护路由由认证状态控制；生产服务连接由集成负责人配置。
4. `src/modules/auth` 使用注册、登录、退出及当前账户接口。路由守卫通过 `/auth/me` 恢复会话，`authentication_required` 触发会话失效和登录导航，凭据错误在表单反馈。共享客户端携带 Cookie；跨源部署由部署层配置精确的 CORS 来源。状态变更请求按[工作区集成约定](workspace-integration.md#身份与接口边界)校验来源。退出或会话变化取消业务请求并重挂工作区，运行和决定标识按账号隔离。个人资料编辑及材料操作继续按实际账户与业务契约接入。
5. `.env.local` 中的 `API_PROXY_TARGET` 指向实际启动的后端；只在显式指定时启用开发代理。生产部署须提供 `/api` 的同源反向代理，以及 Vue Router 的 SPA 深链接回退。`npm run preview` 只检查静态构建，不承担业务服务转发。
6. 来源与条件、计划及正式任务分别通过 `workspaceIntegrations.modules.sources`、`plan`、`tasks` 注册。各组件接收 `matterId` 和只读用途的 `matter`，写入完成后触发 `changed`，父工作区重读事项。同事项重读保持业务组件，事项变化时清除旧上下文。正式任务页读取当前事项的任务列表，展示进度及前置任务，并可回到产生任务的计划版本与计划项。

接口和模块约定见[工作区集成约定](workspace-integration.md)。

## Agent 分析超时与反向代理

Agent 启动请求同步返回，浏览器默认等待 420 秒。后端的 `OFFERPILOT_MODEL_TIMEOUT_SECONDS` 是单次模型调用的上限，端到端时限还要覆盖抽取、规划、来源读取和持久化。Vite 开发代理为 Agent 启动路由使用 `VITE_AGENT_RUN_TIMEOUT_SECONDS` 加 30 秒余量，其他 API 沿用共享代理配置。

生产部署需在实际反向代理和入口网关为分析请求提供相同或更长的响应等待时间。使用默认浏览器预算时，Nginx 可将下例放入现有同源 `server` 配置，并保留现有通用 `/api/` 转发、鉴权及 SPA 回退。确认这条规则实际匹配 Agent 启动路由。

```nginx
location ~ ^/api/v1/matters/[^/]+/agent-runs/?$ {
    proxy_pass http://127.0.0.1:8000;
    proxy_read_timeout 450s;
    proxy_send_timeout 450s;
}
```

修改浏览器预算后应重新构建，并同步核对每层网关的空闲和总响应时限。通过实际部署地址复测慢速分析，记录 HTTP 状态、耗时、运行 ID 和候选 ID。遇到 502、504 或前端等待超时，先读取已保存的来源和候选结果，核对后再尝试。如入口平台存在不可调整的短时限，需要由后端提供立即返回运行 ID 并支持状态查询的接口，再将前端切换为按 ID 查询。

Pilot 助手使用 SSE 流式返回，Vite 开发代理为 `/api/v1/chat/` 设置 600 秒读写超时。生产反向代理须关闭该路径的响应缓冲：

```nginx
location ~ ^/api/v1/chat/ {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_buffering off;
    proxy_read_timeout 600s;
    proxy_send_timeout 600s;
}
```

## 交互约束

- 事项 ID 只采用后端返回的 UUID，概览重新读取服务端内容。非法参数与未知路由提供恢复入口。
- 读取时取消旧请求，并使用请求序号阻止旧响应覆盖；切换事项清除前一事项内容。
- 未连接、加载、真实空结果、读取失败分别展示。未读取不表示没有事项。
- 表单仅在页面内保留；离开未保存表单会提示。保存中禁止重复提交和路由离开。
- 创建请求网络异常、服务异常或响应无法核验时，写入结果视为未知。当前创建契约没有幂等键或操作查询，需先到列表核对，禁止自动重试或声称未写入。
- 来源模块支持公开 HTML 通知与 PDF 读取、关联来源与历史快照、原文和要求引用展示；候选模块支持计划审阅、确认/拒绝、稳定操作标识重试及确认后的任务重读。
- 来源要求返回 `self_check` 时，逐条展示四态自查结论、判断原因、缺失信息与缺口出处；字段未返回时提示尚无可读取结果。后端保存结果并按事项提供读取，联调需使用当前迁移并在登录后验证刷新及重启恢复。
- 来源页可对已读取或选择的公开来源发起 Agent 分析、查询运行状态，并刷新已保存的来源与候选结果。等待补充、失败、运行找不到和结果未知分别提示；分析请求不创建正式任务。按账户和事项保存到当前标签页的运行标识仅辅助查询，业务结果始终由来源和候选接口重新读取。
- 个人事实库提供六类事实的自主新建、更新与停用；“其他”事实从要求缺失项跳转补充。来源页提供排名补录、正整数及范围校验、本人真实性确认、用户级保存与读取，以及保存后重新自查。保存后重读核对版本，再由 Agent 读取后端的当前用户事实；未保存输入不参与自查，失败保留输入。缺少来源时可先保存，满足条件后仅重新自查。本地比例展示不判断资格。
- 设置页的个人资料读取并展示当前用户的事实访问披露信息。常驻授权通过开关打开或关闭，覆盖全部事项与全部模型用途。分析区显示当前授权状态；开关关闭时可为下一次分析申请临时同意，请求携带该同意标识，服务端在创建运行前消费。未授权运行仍可发起，模型请求不含个人事实；临时同意无效时提示重新申请。
