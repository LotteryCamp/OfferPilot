# 运行配置

| 项目 | 内容 |
| :--- | :--- |
| 适用范围 | 多用户后端 |
| 配置文件 | 由 `OFFERPILOT_CONFIG_FILE` 指定，YAML，UTF-8 |
| 管理员接口 | `GET/PATCH /api/v1/admin/settings` |
| 相关文档 | [账户、登录与管理员接口](accounts.md)、[后端说明](../../backend/README.md) |

## 1. 配置来源与优先级

配置由三层合并得到，优先级从高到低：

1. 运行配置文件中的字段。
2. 进程环境变量。
3. 代码默认值。

未设置 `OFFERPILOT_CONFIG_FILE` 时，服务只读取环境变量，管理员接口仍可读取当前生效值，写入返回 `409 config_file_not_configured`。部署镜像在容器首次启动时生成该文件，模型、会话、登录限流与时区由该文件配置。

## 2. 文件结构

配置文件只接受可热更新字段。以下字段之外的内容会使整个文件校验失败：

```yaml
model:
  provider: OpenAI 兼容模型服务
  name: gpt-4.1-mini
  api_url: https://api.example.com/v1
  api_key: sk-...
  timeout_seconds: 180
auth:
  session_ttl_seconds: 43200
  remember_session_ttl_seconds: 2592000
  cookie_secure: false
  login_ip_window_seconds: 300
  login_ip_limit: 60
  login_email_window_seconds: 900
  login_email_limit: 5
  login_lock_seconds: 900
source_discovery:
  search_provider: bocha
  bocha_api_key: sk-...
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
timezone: Asia/Shanghai
```

| 字段 | 类型 | 约束 | 对应环境变量 |
| :--- | :--- | :--- | :--- |
| `model.provider` | string | 无 | `OFFERPILOT_MODEL_PROVIDER` |
| `model.name` | string | 无 | `OFFERPILOT_MODEL_NAME` |
| `model.api_url` | string | 无 | `OFFERPILOT_MODEL_API_URL` |
| `model.api_key` | string | 不得只包含空白字符 | `OFFERPILOT_MODEL_API_KEY` |
| `model.timeout_seconds` | number | 大于 0 | `OFFERPILOT_MODEL_TIMEOUT_SECONDS` |
| `auth.session_ttl_seconds` | integer | 1 至 3153600000 | `OFFERPILOT_SESSION_TTL_SECONDS` |
| `auth.remember_session_ttl_seconds` | integer | 1 至 3153600000 | `OFFERPILOT_REMEMBER_SESSION_TTL_SECONDS` |
| `auth.cookie_secure` | boolean | 无 | `OFFERPILOT_COOKIE_SECURE` |
| `auth.login_ip_window_seconds` | integer | 1 至 3153600000 | `OFFERPILOT_LOGIN_IP_WINDOW_SECONDS` |
| `auth.login_ip_limit` | integer | 大于等于 0 | `OFFERPILOT_LOGIN_IP_LIMIT` |
| `auth.login_email_window_seconds` | integer | 1 至 3153600000 | `OFFERPILOT_LOGIN_EMAIL_WINDOW_SECONDS` |
| `auth.login_email_limit` | integer | 大于等于 0 | `OFFERPILOT_LOGIN_EMAIL_LIMIT` |
| `auth.login_lock_seconds` | integer | 1 至 3153600000 | `OFFERPILOT_LOGIN_LOCK_SECONDS` |
| `source_discovery.search_provider` | string | `bocha` 或 `serper`，去除首尾空白并转为小写 | `OFFERPILOT_SOURCE_SEARCH_PROVIDER` |
| `source_discovery.bocha_api_key` | string | 不得只包含空白字符 | `OFFERPILOT_BOCHA_API_KEY` |
| `source_discovery.serper_api_key` | string | 不得只包含空白字符 | `OFFERPILOT_SERPER_API_KEY` |
| `source_discovery.search_api_url` | string | 无 | `OFFERPILOT_SOURCE_SEARCH_API_URL` |
| `source_discovery.search_timeout_seconds` | number | 大于 0 | `OFFERPILOT_SOURCE_SEARCH_TIMEOUT_SECONDS` |
| `source_discovery.search_max_results` | integer | 1 至 50 | `OFFERPILOT_SOURCE_SEARCH_MAX_RESULTS` |
| `source_discovery.crawler_enabled` | boolean | 无 | `OFFERPILOT_SOURCE_CRAWLER_ENABLED` |
| `source_discovery.crawler_max_pages` | integer | 1 至 10 | `OFFERPILOT_SOURCE_CRAWLER_MAX_PAGES` |
| `source_discovery.crawler_per_host_delay_seconds` | number | 大于等于 0 | `OFFERPILOT_SOURCE_CRAWLER_DELAY_SECONDS` |
| `source_discovery.crawler_max_candidates_per_site` | integer | 1 至 100 | `OFFERPILOT_SOURCE_CRAWLER_MAX_CANDIDATES` |
| `source_discovery.patrol_tick_seconds` | integer | 1 至 3153600000 | `OFFERPILOT_PATROL_TICK_SECONDS` |
| `source_discovery.patrol_refresh_interval_seconds` | integer | 1 至 3153600000 | `OFFERPILOT_PATROL_REFRESH_SECONDS` |
| `source_discovery.patrol_discovery_interval_seconds` | integer | 1 至 3153600000 | `OFFERPILOT_PATROL_DISCOVERY_SECONDS` |
| `source_discovery.patrol_batch_size` | integer | 1 至 200 | `OFFERPILOT_PATROL_BATCH_SIZE` |
| `timezone` | string | 合法 IANA 时区 | `OFFERPILOT_TIMEZONE` |

`source_discovery.search_api_url` 留空时使用所选服务的默认地址。

时长字段上限为 3153600000 秒（100 年），超出范围会使登录与过期时间运算溢出。

数据库连接、Redis 连接、监听地址、监听端口、API 前缀、材料导出目录、头像目录、推荐信电子文档目录与来源读取服务地址及令牌不可热更新，出现在文件中直接校验失败。Redis 连接由 `OFFERPILOT_REDIS_URL` 设置，默认 `redis://localhost:6379/0`。中心官方站点索引地址由 `OFFERPILOT_OFFICIAL_INDEX_URL` 设置，留空时禁用中心索引同步。来源读取服务由 `OFFERPILOT_SOURCE_READER_URL` 与 `OFFERPILOT_SOURCE_READER_TOKEN` 配置，修改后需重启进程。

## 3. 启动与重载

| 场景 | 行为 |
| :--- | :--- |
| 文件存在且合法 | 启动时读取，覆盖环境变量 |
| 文件存在但非法 | 启动失败，错误信息列出全部校验问题 |
| 文件不存在 | 按环境变量启动并记录警告；首次管理员保存时创建（部署镜像在启动前已生成） |
| 运行中文件变化 | 每次 HTTP 请求比较文件修改时间与大小，约 1 秒缓存；变化后重新读取、校验并原子替换进程内快照 |
| 重载校验失败 | 保留上一份有效配置并记录错误；文件再次变化时重试 |
| 文件运行中被删除 | 保留当前内存配置并记录错误 |

文件修改时间与大小都未变化时不重复读取。管理员通过接口保存时立即替换内存快照，无需等待下一次请求。读取期间文件被替换时会重新读取，内存快照与版本信息始终对应实际载入的内容；多次尝试仍无法取得稳定内容时按校验失败处理。管理员保存后记录的是本次写入内容的版本信息。

## 4. 生效语义

| 配置 | 生效时点 | 不受影响 |
| :--- | :--- | :--- |
| 模型服务商、名称、地址、密钥、超时 | 下一次模型调用；下一次读取事实访问授权披露 | 已生成的运行结果、已签署的授权记录 |
| 登录限流参数 | 下一次登录请求的检查 | 已存在的计数窗口记录，按新参数继续计算 |
| 会话有效期 | 下一次注册或登录 | 已签发会话的 `expires_at` |
| Cookie Secure | 之后签发的 Cookie | 浏览器已有 Cookie |
| 搜索服务商、地址、密钥、超时、结果上限 | 下一次发现运行 | 已排队或运行中的发现运行 |
| 爬虫开关、翻页、间隔、候选上限 | 下一次爬取 | 已完成的爬取结果 |
| 巡检间隔与批次 | 下一次巡检 tick 读取 | 已投递的巡检任务 |
| 时区 | 之后的期限与“今天”计算 | 已存期限字符串与历史结果 |

一次 Agent 运行在启动时固定一份配置快照，用于期限换算与候选结果持久化；确认与拒绝时的官方期限、业务“今天”和来源可用性检查按请求时的配置计算，与直接确认候选计划的接口一致。模型调用每次使用当时的配置。管理员自身的当前会话同样受上述规则约束。

时区用于把带时刻的官方期限换算为官方期限日期、校验建议准备日、判断仅日期期限是否已过，以及计算业务“今天”。候选计划创建、确认与 Agent 运行校验使用同一套时区规则。

## 5. 管理员接口

以下接口要求管理员会话，普通用户访问返回 `403 admin_required`。

### 5.1 读取当前配置

`GET /api/v1/admin/settings`

```json
{
  "config_file": "/etc/offerpilot/config.yaml",
  "writable": true,
  "settings": {
    "timezone": "Asia/Shanghai",
    "model": {
      "provider": "OpenAI 兼容模型服务",
      "name": "gpt-4.1-mini",
      "api_url": "https://api.example.com/v1",
      "api_key_configured": true,
      "timeout_seconds": 180
    },
    "auth": {
      "session_ttl_seconds": 43200,
      "remember_session_ttl_seconds": 2592000,
      "cookie_secure": false,
      "login_ip_window_seconds": 300,
      "login_ip_limit": 60,
      "login_email_window_seconds": 900,
      "login_email_limit": 5,
      "login_lock_seconds": 900
    },
    "source_discovery": {
      "search_provider": "bocha",
      "bocha_api_key_configured": true,
      "serper_api_key_configured": false,
      "search_api_url": "",
      "search_timeout_seconds": 15,
      "search_max_results": 10,
      "crawler_enabled": true,
      "crawler_max_pages": 3,
      "crawler_per_host_delay_seconds": 1,
      "crawler_max_candidates_per_site": 20,
      "patrol_tick_seconds": 300,
      "patrol_refresh_interval_seconds": 86400,
      "patrol_discovery_interval_seconds": 86400,
      "patrol_batch_size": 20
    }
  }
}
```

`config_file` 未配置时为 `null`，`writable` 为 `false`。`writable` 表示配置文件所在目录是否允许创建临时文件并替换目标文件。模型与搜索服务密钥不返回，只报告 `api_key_configured`、`bocha_api_key_configured` 与 `serper_api_key_configured`；环境变量中的密钥去除首尾空白后为空时报告为未配置。

### 5.2 修改配置

`PATCH /api/v1/admin/settings`

请求体只包含需要修改的字段；未提交的字段保持当前生效值。

```json
{
  "model": {
    "name": "gpt-4.1",
    "api_key": "sk-...",
    "timeout_seconds": 240
  },
  "auth": {
    "login_email_limit": 10
  },
  "source_discovery": {
    "search_provider": "serper",
    "serper_api_key": "sk-...",
    "patrol_discovery_interval_seconds": 43200
  },
  "timezone": "Asia/Shanghai"
}
```

| 规则 | 行为 |
| :--- | :--- |
| 部分字段 | 只写入提交的字段，其他文件内容保持不变 |
| 并发保存 | 通过配置文件同目录的锁文件串行执行，后到的保存会重新读取文件再合并 |
| 密钥字段提交非空字符串 | 写入文件；适用于 `model.api_key`、`source_discovery.bocha_api_key` 与 `source_discovery.serper_api_key` |
| 密钥字段提交空字符串 | 删除文件中的密钥覆盖，回退环境变量 |
| 密钥字段提交仅含空白字符 | `422 validation_error`，文件不写入 |
| 密钥字段未提交 | 保持原值 |
| 保存成功 | `200`，返回与读取接口相同的结构 |
| 未设置 `OFFERPILOT_CONFIG_FILE` | `409 config_file_not_configured` |
| 字段非法或文件现有内容非法 | `422 validation_error`，`details.issues` 列出全部问题，文件不写入 |
| 写盘失败 | `500 config_write_failed`，内存配置保持原值 |

写入使用同目录临时文件与 `os.replace` 原子替换，权限设为 `0600`。管理员保存时，文件中的值只覆盖对应字段，不会把环境变量值固化到文件中。

## 6. 部署注意

- 部署镜像在容器首次启动时由 `deploy/seed_config.py` 生成该文件，初始内容为模型、会话、登录限流与时区的默认值；文件存在时不再生成。部署环境变量只提供数据库连接、浏览器来源与初始管理员。
- 多进程部署时每个进程独立检测文件变化；管理员保存由处理该请求的进程立即生效，其他进程在下一次请求时读取。所有进程须挂载同一份文件。
- 管理员保存时在配置文件同目录创建 `.<文件名>.lock` 锁文件，多个进程的保存请求串行执行；每次保存在持有锁期间重新读取文件、合并本次修改后写入，因此并发保存不会互相覆盖。锁文件由程序自动创建，内容为空，所在目录须可写并与所有进程共享。手工编辑配置文件不经过该锁，应避免与管理接口同时写入。
- 配置文件包含模型密钥，权限应为 `0600`，并排除在版本控制之外。
- 管理员修改配置目前不记录审计日志，与其他管理员操作一致。
- 校验失败不会中断服务，错误写入服务日志；启动阶段的非法文件会使进程退出。
- 受信任的浏览器来源由 `OFFERPILOT_ALLOWED_ORIGINS` 配置，属于环境变量配置，不参与运行配置文件热更新；修改后需重启进程。该来源同时用于状态变更请求的 CSRF 校验。
