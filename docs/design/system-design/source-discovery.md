# 公开来源自动发现架构

## 1. 范围

本方案在现有“用户粘贴链接读取公开来源”和“Agent 消费已给定来源”之上，增加关键词驱动的官方来源发现能力。

覆盖范围：

- 搜索服务 API：博查 Bocha 与 Serper 两套适配器，部署时启用其一。
- 官方站点爬虫：管理员维护学校域名与通知入口，爬虫解析列表页、翻页与同域详情链接。
- 发现触发：按需调用、事项创建、Agent 运行、定时巡检。
- 查询来源：事项结构化字段、工作区名称的本地词项抽取、模型扩展查询。
- 结果处置：高相关候选自动读取并登记为共享只读来源，进入事项来源链。
- 管理员接口：搜索服务配置、官方站点清单、巡检间隔。

不覆盖：

- 需要登录、验证码或 JavaScript 渲染后才能取得正文的页面。
- 自动创建候选计划、正式任务或对外提交。
- 用户上传截图与私有文件转入官方信息层。
- 对已登记来源之外的内容做全文检索。

## 2. 设计原则

1. 发现、读取、登记分离。发现只产出候选 URL；读取沿用现有安全读取层；登记沿用现有来源与快照规则。
2. 外发查询只含公开事项描述。工作区名称只在本地抽词，不原样发送到搜索服务、爬虫或模型。
3. 官方性由站点清单与页面身份共同判定，搜索排名、标题和域名后缀只作信号。
4. 判定使用确定性评分，模型只参与查询扩展，不参与候选取舍。
5. 每个候选都留痕：来源通道、查询、评分、处置、拒绝原因、读取错误码。
6. 来源登记保持共享只读；检索运行、候选与查询属于当前用户和当前事项。

## 3. 总体结构

```mermaid
flowchart LR
    U["用户操作"] --> API["业务 API"]
    SCH["定时调度"] --> QUEUE["Redis 队列"]
    API --> QUEUE
    QUEUE --> WORKER["发现与刷新 Worker"]
    WORKER --> QP["查询规划"]
    QP --> SEARCH["搜索服务适配器"]
    QP --> CRAWL["官方站点爬虫"]
    CRAWL --> REG[("官方站点清单")]
    SEARCH --> MERGE["候选归一化与评分"]
    CRAWL --> MERGE
    MERGE --> READER["安全读取层"]
    READER --> REGISTER["来源登记与快照"]
    REGISTER --> CHAIN[("事项来源链")]
    CHAIN --> AGENT["Agent 分析"]
    API --> AGENT
```

模块划分：

| 模块 | 路径 | 职责 |
| :--- | :--- | :--- |
| 发现端口 | `backend/src/backend/sources/discovery/ports.py` | 查询、候选、搜索通道协议 |
| 查询规划 | `backend/src/backend/sources/discovery/queries.py` | 结构化查询、本地抽取、模型扩展、字段校验 |
| 搜索适配 | `backend/src/backend/sources/discovery/search_api.py` | 博查与 Serper 请求、响应解析、超时与限额 |
| 站点爬虫 | `backend/src/backend/sources/discovery/crawler.py` | 站点清单匹配、列表页解析、翻页、抓取节流 |
| 候选判定 | `backend/src/backend/sources/discovery/scoring.py` | 预评分、页面身份复核、阈值与上限 |
| 发现编排 | `backend/src/backend/sources/discovery/service.py` | 运行状态、查询、通道合并、读取登记 |
| 安全读取扩展 | `backend/src/backend/sources/reader.py` | 暴露原始文档获取，供爬虫解析链接 |
| 刷新服务 | `backend/src/backend/services/source_refresh.py` | 已登记来源版本刷新与当前快照守卫 |
| 任务入口 | `backend/src/backend/jobs/discovery.py` | Redis 队列任务与巡检 tick |
| 管理接口 | `backend/src/backend/routers/admin_source_sites.py` | 官方站点清单维护 |

## 4. 查询规划

### 4.1 公开描述

查询只使用以下字段：

| 字段 | 来源 | 说明 |
| :--- | :--- | :--- |
| `type_code` | 事项 | 决定查询模板与领域词 |
| `scope_year` | 事项 | 适用年度 |
| `school`、`college`、`department` | `scope_attrs` | 学校、学院、系 |
| `program`、`major`、`track`、`category`、`degree` | `scope_attrs` | 专业、方向、类别、学位 |
| `competition`、`edition`、`stage`、`organizer` | `scope_attrs` | 竞赛名称、届次、阶段、主办方 |
| `intake_year`、`region` | `scope_attrs` | 入学年度、地区 |
| `keywords` | `scope_attrs` | 用户补充的公开关键词，字符串数组，每项最多 40 字符、最多 8 项 |

`PUBLIC_SCOPE_ALLOWLIST` 增加竞赛字段；`sanitize_public_scope_attrs` 支持字符串数组，逐项截断并限制数量。

工作区名称用于本地词项抽取。抽取只保留命中领域词表、结构化字段值或年度的词项；原始名称不进入任何外发请求。

### 4.2 确定性查询

推免事项的模板：

| 模板 | 说明 |
| :--- | :--- |
| `{school} {college} {year} 推免 通知` | 学院层面工作通知 |
| `{school} 推荐免试研究生 {year} 实施办法` | 学校层面实施办法 |
| `{school} {college} 推免 名额 公示` | 名额与公示 |
| `{school} {program} 推免 {year}` | 专业层面通知 |
| `{school} 夏令营 {year} {program}` | 夏令营与预推免 |

`purpose=admission` 时 `{school}` 取目标学校，模板改为：

| 模板 | 说明 |
| :--- | :--- |
| `{school} 接收推免生 {year} 通知` | 接收工作通知 |
| `{school} 推免 接收 办法 {year}` | 接收办法 |
| `{school} 预推免 {year} {program}` | 预推免与专业通知 |
| `{school} 夏令营 {year} {program}` | 夏令营 |
| `{school} {program} 推免 {year}` | 专业层面通知 |

`purpose=recommendation` 时 `{school}` 取本校，沿用第一组模板；缺少 `purpose` 的历史事项沿用 `scope_attrs.school`。

竞赛事项的模板：

| 模板 | 说明 |
| :--- | :--- |
| `{school} {competition} {year} 通知` | 校内通知 |
| `{competition} {year} 竞赛 规则` | 主办方规则 |
| `{school} {competition} 报名 {year}` | 报名入口 |

字段缺失时省略对应词项。年度同时生成 `{year}` 与 `{year - 1}` 两个候选，覆盖跨年度发布。

### 4.3 模型扩展

模型调用只接收 4.1 的公开字段与确定性查询，输出 2 至 5 条补充查询。

校验规则：

- 每条查询 4 至 80 字符，单行，无控制字符。
- 必须包含年度、学校或事项类型词之一。
- 拒绝含姓名、证件号、成绩、联系方式、私人沟通内容的查询。
- 模型不可用时跳过扩展，确定性查询继续执行，运行状态记为 `partial`。

### 4.4 上限

| 项 | 上限 |
| :--- | :--- |
| 每次运行的查询数 | 8 |
| 每个通道返回的候选数 | 10 |
| 自动读取的候选数 | 5 |
| 单条查询外发长度 | 80 字符 |

## 5. 发现通道

### 5.1 搜索服务

协议：

```python
class SearchProvider(Protocol):
    name: str

    def search(
        self, query: DiscoveryQuery, *, limit: int, deadline: float
    ) -> list[DiscoveredCandidate]: ...
```

`DiscoveryQuery` 包含查询文本与来源（`structured`、`extracted`、`model`、`keyword`）；`DiscoveredCandidate` 包含 `provider`、`rank`、`url`、`title`、`snippet`、`site_name`。

适配器：

| 服务 | 请求 | 响应字段 |
| :--- | :--- | :--- |
| 博查 Bocha | `POST /v1/web-search`，Bearer 认证，`{query, count, summary}` | `data.webPages.value[].name/url/snippet/siteName` |
| Serper | `POST /search`，`X-API-KEY`，`{q, gl, hl, num}` | `organic[].title/link/snippet` |

部署配置启用一个搜索服务。两个适配器读取同一份运行配置，密钥只保存在服务端配置文件，管理接口返回掩码。

### 5.2 官方站点爬虫

站点清单存入数据库，由中心索引同步，管理员可追加本地站点：

- 一个站点对应一个学校域名，包含学校名称、别名、域名、启用状态与备注。
- 一个站点包含多个入口，入口为通知列表页 URL、说明与用途，可分别启用。
- 入口用途为 `recommendation`（本校推荐）、`admission`（外校接收）或 `both`（通用）。
- 中心索引提供 `central_id`、学校、别名、域名与入口；管理员保留本地启停、备注与本地追加站点。
- 发现运行时按事项的主学校匹配站点：`recommendation` 用本校，`admission` 用目标学校；学校名称与别名均可匹配。
- 入口按用途过滤：推荐事项读取 `recommendation` 与 `both`，接收事项读取 `admission` 与 `both`。
- 未匹配到学校时跳过爬虫，仅使用搜索服务。

抓取流程：

1. 读取入口页，解析同域链接与分页链接。
2. 保留标题或锚文本命中事项类型词、年度、学院或专业的链接。
3. 跟随分页，最多 `max_pages` 页。
4. 每个主机按 `per_host_delay_seconds` 节流；读取 `robots.txt` 并遵守其中规则。
5. 输出候选，`provider=crawler`，`rank` 按页面顺序。

安全读取层新增 `fetch_public_document`，返回原始响应体、内容类型、最终 URL。爬虫使用该函数取得 HTML，再用独立的链接解析器提取锚点。SSRF 校验、重定向逐跳复核、大小限制与超时沿用现有实现。

### 5.3 中心索引同步

中心索引由独立数据仓库维护，发布为静态 JSON，部署端通过 `OFFERPILOT_OFFICIAL_INDEX_URL` 读取：

```json
{
  "revision": 12,
  "generated_at": "2026-12-04T00:00:00Z",
  "sites": [
    {
      "external_id": "fzu",
      "school": "福州大学",
      "aliases": ["福大"],
      "domain": "fzu.edu.cn",
      "entries": [
        {
          "url": "https://yjsy.fzu.edu.cn/tzgg.htm",
          "label": "研究生院",
          "purpose": "recommendation"
        }
      ]
    }
  ]
}
```

合同校验：

- `revision` 为正整数，单调递增。
- `external_id` 为小写 slug，发布后保持不变并作为中心记录身份；`domain` 为不带协议的裸域名；全文件内 `external_id` 与 `domain` 唯一。
- 同一学校可出现多个站点；学校名称与别名在整个文件内只归属一个学校。
- 入口 URL 必须位于站点域名内，协议为 HTTP(S)，不含账号信息；单个站点最多 20 个入口。
- 响应内容类型为 JSON，单文件不超过 8 MiB。

合并规则：

| 场景 | 行为 |
| :--- | :--- |
| 新中心记录 | 插入站点与入口，`source=central` |
| 已有中心记录 | 更新学校、别名、域名与入口；保留本地备注与启停覆盖 |
| 本地站点域名与中心记录一致 | 转为中心记录，保留本地备注，并以本地启用状态作为启停覆盖 |
| 中心记录从索引消失 | 保留站点与入口，置 `central_missing=true` 并停用 |
| 索引版本不高于已同步版本 | 不写入站点，只更新尝试时间 |
| 域名归属冲突 | 整次同步回滚，记录错误，保留前一版本 |

同步在单个数据库事务内完成，使用事务级 advisory lock 串行化并发同步。手动同步由管理接口触发；定时同步挂在巡检 tick 上，距上次尝试满 24 小时执行一次。同步失败只记录错误，不影响巡检与来源刷新。

### 5.4 合并与去重

- URL 规范化：去掉 fragment，主机转小写，保留路径与查询。
- 跨通道按规范化 URL 去重；同一 URL 保留评分最高的通道记录。
- 已在 `ops.source` 登记的 URL 仍进入候选，处置记为 `duplicate`，读取结果复用现有快照。
- 已在本次运行候选中出现的 URL 不再重复读取。

## 6. 判定与登记

### 6.1 预评分

预评分只使用搜索结果元数据与站点清单：

| 信号 | 分值 |
| :--- | :--- |
| 域名命中官方站点清单 | +4 |
| 域名属于 `.edu.cn` 或 `.gov.cn` | +2 |
| 标题或摘要含事项类型核心词 | +2 |
| 标题或摘要含适用年度或上年 | +2 |
| 标题或摘要含学校、学院或专业 | +1 |
| URL 路径呈通知、公告或详情形态 | +1 |
| 标题或摘要含转载、聚合站、来源非官方 | -4 |
| 标题或摘要含无关主题 | -3 |
| 页面需要登录、验证码或属于报名系统 | -5 |

进入读取阶段的阈值：`score >= 6`，且满足以下之一：

- 域名命中官方站点清单；
- 域名属于教育或政府域名，且学校名称出现在命中内容中。

搜索排名不参与阈值判断。

### 6.2 页面身份复核

读取成功后，使用页面标题、前若干个片段与最终域名复核：

| 条件 | 结果 |
| :--- | :--- |
| 域名命中官方站点清单，且页面含学校或学院名称 | 登记，`auto_check_status=passed` |
| 域名属于 `.edu.cn` 或 `.gov.cn`，且页面含学校或学院名称 | 登记，`auto_check_status=pending` |
| 域名不属于官方站点清单，且无法确认学校身份 | 拒绝，原因 `official_identity_unclear` |
| 页面正文不含事项类型词或适用年度 | 拒绝，原因 `out_of_scope` |

`auto_check_status=pending` 的来源可以进入来源链与 Agent 分析；Agent 的自动检查与缺口规则继续生效。

### 6.3 自动登记

对通过复核的候选依次执行：

1. 调用 `read_public_source` 读取 HTML 或 PDF。
2. 调用 `register_source` 登记来源与快照，`origin` 写入 `search_api` 或 `site_crawler`。
3. 建立 `core.matter_source` 关联。
4. 将候选处置更新为 `registered`，记录 `source_id` 与 `snapshot_id`。

登记失败或冲突时记录拒绝原因，不覆盖既有来源，不中断同一运行的其他候选。

### 6.4 当前快照守卫

刷新与发现可能并发。登记新快照时：

- 只增快照，不修改历史内容。
- 新快照按 `fetched_at` 与既有当前快照比较；较早获取的结果只保留为历史，不设为当前。
- 新快照成为当前时，旧当前快照在同一事务内改设为非当前。
- 同一 URL 的读取与登记由现有 URL 咨询锁串行化；刷新任务在同一锁内完成读取前的版本记录与登记。

### 6.5 分析边界

发现只负责登记来源，不自动发起 Agent 分析、不生成候选计划、不创建任务。

Agent 运行触发发现时，登记后的来源作为本次运行的输入，分析由运行本身完成。

## 7. 数据模型

基础迁移为 `0029_source_discovery.sql`，中心索引扩展为 `0030_official_index.sql`。

### 7.1 发现运行

`core.retrieval_run`：

| 列 | 类型 | 约束 |
| :--- | :--- | :--- |
| `id` | uuid | 主键 |
| `workspace_id` | uuid | 非空 |
| `user_id` | uuid | 非空，引用 `core.app_user` |
| `matter_id` | uuid | 非空，引用 `core.matter` |
| `trigger` | varchar(24) | `user`、`matter_created`、`agent_run`、`patrol` |
| `status` | varchar(24) | `queued`、`running`、`succeeded`、`partial`、`failed`、`interrupted` |
| `queries` | jsonb | 查询数组，元素含 `text`、`source` |
| `provider` | varchar(24) | `bocha`、`serper`、`crawler`、`mixed` |
| `stats` | jsonb | 查询数、候选数、登记数、拒绝数、读取失败数、重复数与跳过数 |
| `error` | jsonb | 可空，结构化失败信息 |
| `operation_id` | varchar(200) | 可空，事项内唯一 |
| `created_at`、`started_at`、`finished_at` | timestamptz | 时间 |

约束与索引：

- 唯一索引 `(matter_id, operation_id)`，忽略空值。
- 索引 `(matter_id, created_at DESC)`。
- 状态检查约束。
- 行级安全按 `core.matter.workspace_id` 过滤，与应用角色策略一致。

### 7.2 发现候选

`core.retrieval_item`：

| 列 | 类型 | 约束 |
| :--- | :--- | :--- |
| `id` | uuid | 主键 |
| `run_id` | uuid | 非空，引用 `core.retrieval_run`，级联删除 |
| `provider` | varchar(24) | `bocha`、`serper`、`crawler` |
| `rank` | integer | 通道内排名 |
| `url` | varchar(500) | 原始 URL |
| `canonical_url` | varchar(500) | 规范化 URL |
| `title` | varchar(500) | 可空 |
| `snippet` | text | 可空 |
| `score` | integer | 可空 |
| `decision` | varchar(24) | `registered`、`rejected`、`read_failed`、`duplicate`、`skipped` |
| `reason` | varchar(64) | 可空 |
| `source_id`、`snapshot_id` | uuid | 可空 |
| `read_error_code` | varchar(64) | 可空 |
| `created_at` | timestamptz | 时间 |

约束与索引：

- 唯一索引 `(run_id, canonical_url)`。
- 索引 `(run_id, decision)`。
- 行级安全通过 `core.retrieval_run.matter_id` 过滤。

### 7.3 来源刷新

`ops.source_refresh_run`：

| 列 | 类型 | 约束 |
| :--- | :--- | :--- |
| `id` | uuid | 主键 |
| `status` | varchar(24) | `running`、`succeeded`、`partial`、`failed`、`interrupted` |
| `stats` | jsonb | 检查数、更新数、未变化数、失败数 |
| `started_at`、`finished_at` | timestamptz | 时间 |

`ops.source_refresh_item`：

| 列 | 类型 | 约束 |
| :--- | :--- | :--- |
| `id` | uuid | 主键 |
| `run_id` | uuid | 非空，引用 `ops.source_refresh_run`，级联删除 |
| `source_id` | uuid | 非空，引用 `ops.source` |
| `previous_snapshot_id` | uuid | 可空 |
| `new_snapshot_id` | uuid | 可空 |
| `outcome` | varchar(24) | `unchanged`、`updated`、`failed` |
| `error_code` | varchar(64) | 可空 |
| `created_at` | timestamptz | 时间 |

刷新记录属于系统运行数据，不含用户查询与个人字段。

### 7.4 官方站点清单

`ops.official_site`：

| 列 | 类型 | 约束 |
| :--- | :--- | :--- |
| `id` | uuid | 主键 |
| `school` | varchar(120) | 非空 |
| `domain` | varchar(255) | 非空，唯一 |
| `enabled` | boolean | 默认 `true` |
| `notes` | text | 可空 |
| `central_id` | varchar(64) | 中心记录标识；本地站点为空 |
| `aliases` | text[] | 学校简称与常见写法，默认空数组 |
| `source` | varchar(16) | `central` 或 `local` |
| `local_enabled` | boolean | 管理员对中心记录的启停覆盖；为空时跟随中心 |
| `central_missing` | boolean | 中心记录已移除，保留本地数据并停用 |
| `created_at`、`updated_at` | timestamptz | 时间 |

`ops.official_site_entry`：

| 列 | 类型 | 约束 |
| :--- | :--- | :--- |
| `id` | uuid | 主键 |
| `site_id` | uuid | 非空，引用 `ops.official_site`，级联删除 |
| `url` | varchar(500) | 非空 |
| `label` | varchar(120) | 可空 |
| `enabled` | boolean | 默认 `true` |
| `purpose` | varchar(16) | `recommendation`、`admission` 或 `both` |
| `created_at`、`updated_at` | timestamptz | 时间 |

唯一索引 `(site_id, url)` 与 `central_id` 部分唯一索引。站点清单为共享管理数据，管理员可修改本地站点、中心记录的启停与备注。

`ops.official_index_sync` 保存中心索引的同步状态：

| 列 | 类型 | 约束 |
| :--- | :--- | :--- |
| `singleton` | boolean | 主键，固定为 `true` |
| `revision` | bigint | 可空，最近成功版本 |
| `source_url` | text | 可空 |
| `synced_at`、`attempted_at` | timestamptz | 可空 |
| `site_count` | integer | 非空，最近成功文件的站点数 |
| `error` | jsonb | 可空，最近失败的错误码、消息与时间 |
| `updated_at` | timestamptz | 时间 |

同步状态表仅保留一行。

### 7.5 既有表扩展

`ops.source` 增加 `origin`：

| 值 | 含义 |
| :--- | :--- |
| `manual_url` | 用户粘贴链接读取或调用方登记 |
| `search_api` | 搜索服务发现 |
| `site_crawler` | 官方站点爬虫发现 |

默认 `manual_url`，新登记时由发现服务写入。来源刷新沿用既有 `origin`。

`core.matter` 增加 `patrol_enabled boolean NOT NULL DEFAULT false`。事项概览视图补充该字段。

## 8. 触发与任务执行

### 8.1 任务基础设施

- compose 增加独立 `redis` 服务与内部网络连接；应用容器通过 `OFFERPILOT_REDIS_URL` 访问。
- 使用 RQ 3 与内置调度器；应用容器内由 supervisord 增加 worker 进程：

```text
rq worker --with-scheduler discovery refresh
```

- 队列：`discovery` 处理关键词发现，`refresh` 处理来源刷新。
- 任务载荷只传运行标识：`run_id`、`matter_id`、`workspace_id`、`user_id`。Worker 从数据库读取事项与配置。
- 失败重试：搜索服务网络错误、读取超时与 5xx 最多重试 3 次，间隔 60、300、900 秒。业务拒绝不重试。
- 启动清理：应用启动时把 `running` 超过任务时限的发现运行标记为 `interrupted`；RQ 负责重新投递未开始的任务。

### 8.2 按需发起

1. 客户端调用 `POST /matters/{id}/source-discoveries`，携带 `operation_id` 与可选 `keywords`。
2. 服务校验事项归属、关键词格式、同一事项无进行中的运行。
3. 写入 `core.retrieval_run`，状态 `queued`，投递 `discovery` 队列。
4. 客户端轮询运行详情，直到终态。
5. 运行完成后客户端重读事项来源列表。

同一 `operation_id` 的重复请求返回已有运行。

### 8.3 事项创建

1. `create_matter` 在同一事务内写入事项与 `core.retrieval_run`，状态 `queued`，触发方式 `matter_created`。
2. 事务提交后投递队列；投递失败时把运行标记为 `failed`，错误码 `queue_unavailable`，事项创建仍然成功。
3. 运行状态通过发现运行接口读取；失败后可重新发起。

### 8.4 Agent 运行

请求契约调整：

| 字段 | 变化 |
| :--- | :--- |
| `source_urls` | 改为可空，最多 10 项 |
| `auto_discover` | 新增，布尔，默认 `false` |
| `discovery_keywords` | 新增，字符串数组，最多 8 项 |

校验：`source_urls` 为空时必须 `auto_discover=true`。

运行流程：

1. 读取事项与公开描述，执行一次同步发现，预算 90 秒，触发方式 `agent_run`。
2. 合并手动 URL 与已登记发现来源，按快照去重。
3. 覆盖率检查：至少一个来源命中事项类型词与适用年度；未命中时执行一次补充发现，补充查询排除已尝试 URL。
4. 使用合并后的来源启动现有编排器。
5. 发现运行与 Agent 运行分别持久化；发现失败时 Agent 运行继续使用手动来源，并在运行结果中记录来源缺口。
6. 补充发现只执行一次，不循环。

### 8.5 定时巡检

调度器每 `tick_seconds` 触发一次巡检 tick：

| 任务 | 对象 | 频率 |
| :--- | :--- | :--- |
| 来源刷新 | 所有活跃事项关联的来源，按 `last_fetched_at` 去重 | `refresh_interval_seconds` |
| 关键词发现 | `patrol_enabled=true` 的事项 | `discovery_interval_seconds` |
| 中心索引同步 | 已配置中心索引地址的部署 | 24 小时 |

来源刷新：

- 每批最多 `batch_size` 个来源。
- 读取成功且内容未变化时更新 `last_fetched_at`，记录 `unchanged`。
- 内容变化时登记新快照，记录 `updated`，不改动来源状态。
- 读取失败时记录 `failed` 与错误码，不把来源标记为撤回或失效。
- 版本序按 6.4 的当前快照守卫处理。

关键词发现：

- 只对用户开启巡检的事项执行。
- 同一事项已有 `queued` 或 `running` 运行时跳过本次。
- 查询与处置写入该事项的 `core.retrieval_run`，通过发现运行接口查看。

## 9. 接口

### 9.1 事项发现运行

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `POST` | `/api/v1/matters/{matter_id}/source-discoveries` | 发起发现运行 |
| `GET` | `/api/v1/matters/{matter_id}/source-discoveries` | 读取最近运行 |
| `GET` | `/api/v1/matters/{matter_id}/source-discoveries/{run_id}` | 读取运行、查询、候选与登记结果 |
| `PUT` | `/api/v1/matters/{matter_id}/patrol` | 开启或关闭事项巡检 |

发起请求：

```json
{
  "operation_id": "0f3e2f6b-7f0c-4c2c-9a37-5d3d2f9a0d1e",
  "keywords": ["计算机学院", "2027 推免"]
}
```

运行详情响应：

```json
{
  "run": {
    "id": "6a2a3d7e-1d2e-4f3a-9a11-1f2b3c4d5e6f",
    "matter_id": "2f0b8a5e-5d3f-4f0a-9c1a-8f7e6d5c4b3a",
    "trigger": "user",
    "status": "succeeded",
    "queries": [
      { "text": "示例大学 计算机学院 2027 推免 通知", "source": "structured" }
    ],
    "provider": "mixed",
    "stats": {
      "queries": 5,
      "candidates": 12,
      "registered": 3,
      "rejected": 8,
      "read_failed": 1,
      "duplicate": 0,
      "skipped": 0
    },
    "error": null,
    "created_at": "2026-12-04T10:00:00+08:00",
    "started_at": "2026-12-04T10:00:02+08:00",
    "finished_at": "2026-12-04T10:00:41+08:00",
    "items": [
      {
        "id": "c7e3a4b5-6d8f-4a9b-8e0c-1d2e3f4a5b6c",
        "provider": "bocha",
        "rank": 1,
        "url": "https://cs.example.edu.cn/tzgg/2027-tuimian.html",
        "title": "2027 年推荐免试研究生工作通知",
        "score": 11,
        "decision": "registered",
        "reason": null,
        "source_id": "a9c1e2d3-4b5f-4a6e-8c7d-9e0f1a2b3c4d",
        "snapshot_id": "b8d2f3e4-5c6a-4b7f-9d8e-0f1a2b3c4d5e",
        "read_error_code": null,
        "created_at": "2026-12-04T10:00:30+08:00"
      }
    ]
  }
}
```

状态码：

| 状态码 | 错误码 | 场景 |
| :--- | :--- | :--- |
| `202` | — | 运行已排队 |
| `409` | `discovery_already_running` | 同一事项已有排队或运行中的发现 |
| `422` | `validation_error` | 关键词数量、长度或字符不合规，`details.issues` 列出字段路径 |
| `429` | `discovery_rate_limited` | 当前用户 5 分钟内已发起 3 次发现 |
| `503` | `discovery_queue_unavailable` | Redis 不可用 |
| `404` | `discovery_run_not_found` | 运行不存在或不属于当前事项 |

### 9.2 Agent 运行

`POST /api/v1/matters/{matter_id}/agent-runs` 请求体新增：

```json
{
  "source_urls": [],
  "auto_discover": true,
  "discovery_keywords": ["计算机学院"]
}
```

`source_urls` 与 `auto_discover` 至少满足一项。

### 9.3 管理接口

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/v1/admin/source-sites` | 列出站点与入口，返回中心索引同步状态 |
| `POST` | `/api/v1/admin/source-sites` | 新增本地站点与入口 |
| `POST` | `/api/v1/admin/source-sites/sync` | 立即拉取并合并中心索引 |
| `PATCH` | `/api/v1/admin/source-sites/{site_id}` | 修改本地站点；中心记录仅允许启停与备注 |
| `DELETE` | `/api/v1/admin/source-sites/{site_id}` | 删除本地站点；中心记录移除后方可删除 |
| `GET` | `/api/v1/admin/settings` | 读取搜索服务与巡检配置，密钥掩码 |
| `PATCH` | `/api/v1/admin/settings` | 修改搜索服务与巡检配置 |

## 10. 安全与合规

### 10.1 外发内容

- 搜索服务与爬虫只接收公开事项描述、确定性查询与用户补充关键词。
- 工作区名称只在本地抽词，原始文本不进入外发请求。
- 模型查询扩展只接收同一份公开描述。
- 外发请求不包含姓名、成绩、证件、联系方式、私人沟通与材料内容。

### 10.2 读取与抓取

- 所有候选 URL 与站点入口都进入现有读取层：仅 HTTP/HTTPS，解析全部地址记录，拒绝环回、私有、链路本地与保留地址，重定向逐跳复核，连接固定到已校验地址。
- 爬虫遵守 `robots.txt`，按主机节流，限制分页数与候选数。
- 搜索服务响应只解析必要字段，不执行其中的脚本或 HTML。
- 读取失败、超限、编码错误与解析错误返回结构化错误码，不保存响应正文。

### 10.3 权限与数据边界

- 发现运行与候选属于当前用户与事项，行级安全按事项工作区过滤。
- 来源、快照与证据保持共享只读；事项关联通过 `core.matter_source` 建立。
- 官方站点清单仅管理员读写。
- 管理接口沿用现有 CSRF 来源校验。
- 搜索服务密钥只保存在服务端配置文件，日志与接口响应均不回显。

### 10.4 速率与额度

| 范围 | 限制 |
| :--- | :--- |
| 每事项并发的发现运行 | 1 |
| 每用户每 5 分钟的发现发起次数 | 3 |
| 每个主机爬取间隔 | 可配置，默认 1 秒 |
| 单次运行自动读取候选数 | 5 |

## 11. 配置

运行配置新增 `source_discovery` 段：

```yaml
source_discovery:
  search_provider: bocha
  bocha_api_key: ""
  serper_api_key: ""
  search_api_url: ""
  search_timeout_seconds: 15
  search_max_results: 10
  crawler_enabled: true
  crawler_max_pages: 3
  crawler_per_host_delay_seconds: 1.0
  crawler_max_candidates_per_site: 20
  patrol_tick_seconds: 300
  patrol_refresh_interval_seconds: 86400
  patrol_discovery_interval_seconds: 86400
  patrol_batch_size: 20
```

环境变量：

| 变量 | 说明 |
| :--- | :--- |
| `OFFERPILOT_REDIS_URL` | Redis 连接串，默认 `redis://localhost:6379/0` |
| `OFFERPILOT_OFFICIAL_INDEX_URL` | 中心官方站点索引 JSON 地址；留空禁用同步 |
| `OFFERPILOT_SOURCE_SEARCH_PROVIDER` | `bocha` 或 `serper` |
| `OFFERPILOT_BOCHA_API_KEY` | 博查 API 密钥 |
| `OFFERPILOT_SERPER_API_KEY` | Serper API 密钥 |
| `OFFERPILOT_SOURCE_SEARCH_API_URL` | 覆盖搜索服务地址，留空使用服务默认地址 |
| `OFFERPILOT_SOURCE_SEARCH_TIMEOUT_SECONDS` | 搜索请求超时 |
| `OFFERPILOT_SOURCE_SEARCH_MAX_RESULTS` | 单次搜索结果上限 |
| `OFFERPILOT_SOURCE_CRAWLER_ENABLED` | 是否启用官方站点爬虫 |
| `OFFERPILOT_SOURCE_CRAWLER_MAX_PAGES` | 站点最大翻页数 |
| `OFFERPILOT_SOURCE_CRAWLER_DELAY_SECONDS` | 同主机爬取间隔 |
| `OFFERPILOT_SOURCE_CRAWLER_MAX_CANDIDATES` | 每站点最大候选数 |
| `OFFERPILOT_PATROL_TICK_SECONDS` | 巡检 tick 间隔 |
| `OFFERPILOT_PATROL_REFRESH_SECONDS` | 来源刷新间隔 |
| `OFFERPILOT_PATROL_DISCOVERY_SECONDS` | 关键词发现间隔 |
| `OFFERPILOT_PATROL_BATCH_SIZE` | 每批事项数 |

`compose.yaml` 增加 `redis` 服务；`deploy/supervisord.conf` 增加 RQ worker；`Dockerfile` 与 `backend/pyproject.toml` 增加 `rq` 依赖。

## 12. 失败与恢复

| 场景 | 行为 |
| :--- | :--- |
| 搜索服务超时或返回错误 | 记录通道错误；站点爬虫继续；运行状态 `partial` |
| 站点清单为空或学校未匹配 | 跳过爬虫，仅使用搜索服务 |
| 入口页读取失败 | 记录该入口错误，不影响其他站点与搜索通道 |
| 候选读取失败 | 候选处置 `read_failed`，记录错误码，继续其他候选 |
| 候选登记冲突 | 候选处置 `rejected`，原因 `source_conflict`，不覆盖既有来源 |
| 刷新读取失败 | 刷新项 `failed`，来源状态与当前快照不变 |
| 刷新获取旧版本 | 只保留历史，不设为当前 |
| Redis 不可用 | 按需发现返回 `503`；事项创建仍成功并把运行标记失败；Agent 运行使用同步发现 |
| 中心索引不可访问或数据无效 | 记录同步错误与尝试时间，保留上一版本站点，巡检继续 |
| 中心索引域名冲突 | 整次同步回滚并记录冲突，保留上一版本 |
| 中心索引未配置 | 跳过定时与手动同步，本地站点照常使用 |
| Worker 重启 | `running` 超时的发现运行标记 `interrupted`；排队任务重新投递 |
| 重复发起 | 相同 `operation_id` 返回已有运行；不同编号且已有运行中时返回 `409` |

## 13. 测试与验收

### 13.1 后端

- 查询规划：字段缺失、年度跨年、关键词上限、原始工作区名称不外发。
- 搜索适配器：本地 HTTP 服务返回博查与 Serper 响应，覆盖成功解析、超时与异常结构。
- 爬虫：校验链接解析、分页识别、同域过滤、年度与类型词过滤。
- 评分与复核：官方站点命中、教育域名身份确认、转载拒绝、无关主题拒绝。
- 登记：同一 URL 去重、同一内容快照复用、`origin` 写入、事项关联。
- 当前快照守卫：并发刷新时旧版本不覆盖当前版本。
- 运行状态：排队、运行、部分成功、失败、中断；`operation_id` 幂等。
- RLS：其他用户无法读取发现运行与候选。
- Agent 运行：空 `source_urls` 且 `auto_discover=true` 时完成发现与抽取；发现失败时保留手动来源与来源缺口。
- 巡检：刷新批次、`patrol_enabled` 过滤、进行中运行去重、单次失败不标记来源撤回。

### 13.2 验收场景

| 场景 | 预期结果 |
| :--- | :--- |
| 按需发起发现 | 返回排队运行；完成后来源列表出现登记的官方通知 |
| 创建事项 | 发现运行排队；投递失败时运行标记失败，事项创建仍成功 |
| Agent 运行不提供 URL | 自动发现并登记来源，继续抽取与候选计划 |
| Agent 运行仅提供无关 URL | 覆盖率检查触发一次补充发现 |
| 搜索服务不可用 | 站点爬虫结果仍可登记，运行状态为部分成功 |
| 候选读取失败 | 其余候选继续，失败原因可见 |
| 刷新已登记来源且内容变化 | 新快照成为当前版本，来源状态不变 |
| 巡检事项关闭 | 不产生关键词发现运行，来源刷新不受影响 |
| 其他用户访问发现运行 | 返回未找到或拒绝 |
| 同一 `operation_id` 重复发起 | 返回同一运行，不重复读取 |

## 14. 实施清单

1. 数据库迁移 `0029_source_discovery.sql`：发现运行、候选、来源刷新、官方站点、`source.origin`、`matter.patrol_enabled` 与 RLS。
2. 数据库迁移 `0030_official_index.sql`：中心索引标识、学校别名、来源与本地覆盖、入口用途、同步状态表与授权。
3. 中心索引合同、拉取、合并、同步状态与巡检挂载。
4. 读取层扩展 `fetch_public_document`，保持现有 SSRF、重定向与大小限制；扩展公开字段白名单与字符串数组清洗。
5. 发现模块：端口、查询规划、博查与 Serper 适配器、爬虫、评分、编排。
6. 刷新服务与当前快照守卫。
7. Redis、RQ、worker、巡检 tick 与 compose/supervisord 配置。
8. 业务接口、管理接口与请求模型。
9. Agent 运行契约与自动发现接入。
10. 更新系统设计、数据库设计、后端 API 与后端模式说明。
11. 后端与验收测试。