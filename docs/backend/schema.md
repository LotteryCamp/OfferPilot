# 数据库 Schema 与迁移

| 项目 | 内容 |
| :--- | :--- |
| 负责人 | 佘博海 |
| 分支 | `feat/matter-task-schema` |
| 契约依据 | `docs/development/core-flow-contract.md` |
| 数据库 | PostgreSQL 16 及以上 |

## 1. 范围

本文描述主流程的首版物理 schema：

> 创建个人事项 → 获取公开来源 → 提取要求并保留出处 → 生成候选计划 →
> 用户确认或拒绝 → 确认后创建个人任务 → 读取任务

结构覆盖事项、模板版本、来源与快照、证据、要求、候选计划、计划项、计划项来源、
计划决定、个人事实、个人任务与事项材料。阶段、四态评估、收件箱和审计在后续迁移中补充。

## 2. 表与视图

### 2.1 业务表（38 张）

| 表 | 用途 | 关键约束 |
| :--- | :--- | :--- |
| `core.app_user` | 账户 | 邮箱唯一；角色为 `applicant` 或 `admin`；密码保存 Argon2id 摘要 |
| `core.workspace` | 个人工作区 | 与用户 1:1 |
| `core.user_session` | 登录会话 | 令牌摘要唯一；保存持久登录标记、有效期与撤销时间 |
| `core.login_throttle` | 登录限流计数 | 主键为桶键；固定窗口计数；邮箱桶保存临时锁定结束时间；桶键只含规范化 IP 网段或邮箱摘要 |
| `core.matter_type` | 事项类型 | `type_code` 唯一，内置 `pre_recommend`、`competition` |
| `core.template_version` | 模板版本 | 类型与版本号唯一；事项引用具体版本 |
| `core.matter` | 个人事项 | 模板版本必填；年度 2020—2100；归档时间与状态一致；`patrol_enabled` 控制是否参与定时关键词发现 |
| `core.matter_source` | 事项来源关联 | 来源读取或登记成功后立即关联；事项与快照唯一 |
| `core.agent_run` | Agent 运行 | 状态与检查点持久化；重启前未完成运行标记为中断 |
| `core.retrieval_run` | 关键词发现运行 | 状态、触发方式、查询、通道与统计持久化；事项内 `operation_id` 唯一 |
| `core.retrieval_item` | 发现候选 | 运行内规范化 URL 唯一；保存评分、处置、拒绝原因与读取错误码 |
| `ops.source_refresh_run` | 来源刷新批次 | 保存批次状态与统计 |
| `ops.source_refresh_item` | 来源刷新项 | 记录来源、前后快照、结果与错误码 |
| `ops.official_site` | 官方站点 | 学校域名唯一；中心索引同步并可本地覆盖 |
| `ops.official_site_entry` | 官方站点入口 | 站点内 URL 唯一；按用途区分本校推荐、外校接收与通用 |
| `ops.official_index_sync` | 中心索引同步状态 | 单行记录版本、同步时间、站点数与最近错误 |
| `ops.source` | 公开来源 | URL 唯一；生命周期与自动检查状态分列；`origin` 记录首次登记方式 |
| `ops.snapshot` | 来源快照 | 同源版本唯一；同源内容哈希唯一；只增不改 |
| `ops.evidence` | 要求证据 | 四元组唯一；来源、快照、要求三者一致 |
| `core.requirement` | 候选要求 | 必须绑定快照；`checked` 与检查时间一致 |
| `core.requirement_self_check` | 要求自查结果 | 每个要求至多一条；四态结论、原因、缺失信息、缺口与 `extract_status` 分开保存 |
| `core.fact` | 用户级个人事实实例 | 基本信息、学业表现与其他类别同键单值；事实键符合 `^[a-z][a-z0-9_.]{0,63}$`；实例状态与停用时间一致 |
| `core.fact_document` | 推荐信电子文档 | 归属用户；保存私有存储键、文件名、类型、大小与内容哈希 |
| `core.fact_version` | 个人事实版本 | 同实例只有一条 `confirmed`；版本号在实例内唯一且递增；状态与时间一致；可引用一份电子文档 |
| `core.model_fact_access_consent` | 模型事实访问常驻授权 | 同用户至多一条 `active`；版本号在用户内唯一；状态与撤回时间一致 |
| `core.model_fact_access_grant` | 模型事实访问临时同意 | 绑定一次运行或材料草拟；同用户同一运行至多一份；状态与绑定标识、使用时间一致 |
| `core.candidate_plan` | 候选计划 | 同事项版本唯一；`op_id` 唯一；依据哈希、完整输入与计划级缺口持久化 |
| `core.candidate_plan_item` | 候选计划项 | 同计划顺序唯一；依赖项必须在同一计划内 |
| `core.candidate_plan_item_source` | 计划项来源定位 | 计划项、快照、定位唯一；来源与快照一致 |
| `core.candidate_plan_decision` | 计划终态决定 | 每个计划至多一条；`operation_id` 唯一 |
| `core.task` | 个人任务 | 仅确认后创建；计划项唯一；完成必须有非空证据 |
| `core.task_status_event` | 任务状态变化 | 记录前后状态、操作者与完成证据；只增不改 |
| `core.material` | 事项材料 | 同事项、类型与要求唯一；关联要求删除时置空 |
| `core.material_version` | 材料版本 | 版本号在材料内唯一；定稿版本冻结 |
| `core.material_export` | 材料导出件 | 版本与操作唯一；只保存私有存储键与摘要 |
| `core.material_operation` | 材料草拟操作 | 主键为用户与操作标识；记录取消状态 |
| `core.chat_conversation` | Pilot 助手会话 | 归属所有者与工作区；可绑定上下文事项；标题 1—120 字符 |
| `core.chat_message` | 助手会话消息 | 同一回合共享 `turn_id`；`seq` 在会话内唯一；标记是否包含个人事实 |
| `core.chat_action` | 助手待确认操作 | `operation_id` 唯一；确认后幂等执行；记录参数、摘要、结果与错误 |

`ops.schema_version` 记录迁移版本、校验和、应用时间与执行耗时。

### 2.2 视图（3 个）

| 视图 | 内容 |
| :--- | :--- |
| `core.v_matter_overview` | 事项、类型、任务完成数、最新计划、巡检开关 |
| `core.v_plan_detail` | 计划、条目数、要求回溯数、来源定位数 |
| `core.v_task_list` | 任务、事项目标、期限、计划状态 |

视图使用 `security_invoker = true`，行级策略作用于底层表。

### 2.3 关系

```mermaid
erDiagram
    app_user ||--|| workspace : owns
    app_user ||--o{ user_session : authenticates
    app_user ||--o{ fact : owns
    app_user ||--o{ fact_document : owns
    fact ||--o{ fact_version : versions
    fact_document ||--o{ fact_version : attaches
    app_user ||--o{ model_fact_access_consent : authorizes
    app_user ||--o{ model_fact_access_grant : grants
    workspace ||--o{ model_fact_access_consent : scopes
    workspace ||--o{ model_fact_access_grant : scopes
    workspace ||--o{ matter : contains
    matter_type ||--o{ template_version : versions
    matter_type ||--o{ matter : classifies
    template_version ||--o{ matter : instantiates
    matter ||--o{ requirement : extracts
    matter ||--o{ candidate_plan : generates
    matter ||--o{ task : has
    matter ||--o{ material : owns
    requirement ||--o{ material : maps
    material ||--o{ material_version : versions
    material ||--o{ material_operation : tracks
    material_version ||--o{ material_export : exports
    source ||--o{ snapshot : versions
    snapshot ||--o{ requirement : anchors
    requirement ||--o{ evidence : cited_by
    candidate_plan ||--o{ candidate_plan_item : contains
    candidate_plan ||--o{ candidate_plan_decision : decides
    candidate_plan_item ||--o{ candidate_plan_item_source : cites
    candidate_plan_item ||--o{ task : materializes
    task ||--o{ task_status_event : logs
    app_user ||--o{ chat_conversation : owns
    workspace ||--o{ chat_conversation : scopes
    matter ||--o{ chat_conversation : contextualizes
    chat_conversation ||--o{ chat_message : contains
    chat_conversation ||--o{ chat_action : tracks
    chat_message ||--o{ chat_action : references
```

归属链从用户开始，经工作区、事项、计划到任务与助手会话：

- `app_user.id` → `workspace.owner_id`
- `app_user.id` → `user_session.user_id`
- `app_user.id` → `fact.owner_id`
- `app_user.id` → `fact_document.owner_id`
- `fact.fact_id` → `fact_version.fact_id`
- `fact_document.document_id` → `fact_version.document_id`
- `workspace.id` → `matter.workspace_id`
- `matter.id` → `requirement.matter_id`
- `matter.id` → `candidate_plan.matter_id`
- `candidate_plan.id` → `candidate_plan_item.plan_id`
- `candidate_plan_item.id` → `candidate_plan_item_source.plan_item_id`
- `candidate_plan.id` → `candidate_plan_decision.plan_id`
- `candidate_plan_item.id` → `task.plan_item_id`
- `task.id` → `task_status_event.task_id`
- `app_user.id` → `chat_conversation.owner_id`
- `workspace.id` → `chat_conversation.workspace_id`
- `chat_conversation.id` → `chat_message.conversation_id`
- `chat_conversation.id` → `chat_action.conversation_id`
- `chat_message.id` → `chat_action.assistant_message_id` 与 `chat_action.tool_message_id`

## 3. 关键字段

### 3.1 候选计划

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `basis_version` | char(64) | 规范化依据输入的 SHA-256 |
| `basis_input` | jsonb | 生成时的完整规范化输入，确认时重算比对 |
| `gaps` | jsonb | 计划级缺口数组，元素结构同 `core.requirement_self_check.gaps` |
| `status` | plan_status | `draft`、`pending`、`confirmed`、`rejected`、`expired` |
| `confirmed_at` | timestamptz | 仅 `confirmed` 非空 |
| `expired_at` | timestamptz | 仅 `expired` 非空 |
| `op_id` | uuid | 确认操作的幂等键；拒绝保持为空 |

### 3.2 候选计划项

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `obligation_nature` | obligation_nature | `required`、`advised`、`optional`、`to_verify` |
| `official_deadline_date` | date | 来源明确给出的日期 |
| `official_deadline_at` | timestamptz | 来源给出具体时刻时填写 |
| `suggested_date` | date | 个人建议准备日 |
| `depends_on_item_ids` | uuid[] | 同一计划内的前置条目 |
| `evidence_required` | boolean | 完成后是否必须提供证据 |

计划项只能在其计划为 `draft` 时写入；计划进入 `pending` 后条目与来源关联冻结。

### 3.3 计划项来源

`plan_item_id`、`source_id`、`snapshot_id`、`locator_kind`、`locator`、`quote`。
唯一键为 `(plan_item_id, snapshot_id, locator)`；触发器校验 `source_id` 与快照的归属一致。

### 3.4 计划决定

`plan_id`、`decision`、`decided_by`、`decided_at`、`operation_id`。
`decision` 取值 `confirmed` 或 `rejected`；`plan_id` 与 `operation_id` 均唯一。
确认决定要求计划状态为 `confirmed` 且 `op_id` 与 `operation_id` 一致；
拒绝决定要求计划状态为 `rejected` 且 `op_id` 为空。决定记录写入后不可修改或删除。

### 3.5 任务

`task` 在计划项字段的基础上增加 `executor_id`、`due_at`、`status`、`completion_evidence`、
`depends_on`。`plan_id` 与 `plan_item_id` 必填，`plan_item_id` 唯一，阻止同一候选条目生成重复任务。
任务依赖在事务提交时校验，必须指向同一事项内已存在的任务。

### 3.6 个人事实

事实实例保存在 `core.fact`：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `fact_id` | uuid | 实例标识 |
| `owner_id` | uuid | 事实所属用户 |
| `category` | varchar(32) | `basic`、`academic`、`language`、`certificate`、`competition`、`experience`、`recommendation`、`other` |
| `fact_key` | varchar(64) | 要求自查使用的语义键 |
| `title` | varchar(120) | 实例标题；证书、竞赛与经历必填 |
| `status` | varchar(16) | `active` 或 `revoked` |
| `created_at` | timestamptz | 实例创建时间 |
| `revoked_at` | timestamptz | 停用时间；仅 `revoked` 非空 |

推荐信电子文档的元数据保存在 `core.fact_document`：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `document_id` | uuid | 文档标识 |
| `owner_id` | uuid | 所属用户 |
| `object_key` | text | 私有存储键，格式为 `{user_id}/{document_id}{扩展名}` |
| `filename` | text | 下载文件名，最长 200 字符 |
| `content_type` | varchar(100) | 按文件内容识别的类型 |
| `byte_size` | integer | 文件字节数，大于 0 |
| `content_hash` | char(64) | 文件内容的 SHA-256 |
| `created_at` | timestamptz | 上传时间 |

事实版本保存在 `core.fact_version`：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `id` | uuid | 版本标识 |
| `fact_id` | uuid | 所属实例 |
| `version_no` | integer | 实例内递增，从 1 开始 |
| `value_text` | text | 服务端生成的展示文本 |
| `value_json` | jsonb | 按类别规范化的值对象 |
| `value_hash` | char(64) | 类别、事实键、标题、值与展示文本的规范化 SHA-256 |
| `document_id` | uuid \| null | 推荐信版本的电子文档；外键 `ON DELETE RESTRICT` |
| `trust_level` | varchar(16) | 固定为 `self` |
| `confirm_status` | fact_status | 接口写入 `confirmed` 与 `superseded` |
| `confirmed_at` | timestamptz | `confirmed` 与 `superseded` 非空 |
| `superseded_at` | timestamptz | 仅 `superseded` 非空 |
| `created_at` | timestamptz | 版本创建时间 |

`ix_fact_version_document` 为 `fact_version(document_id)` 的部分索引，仅覆盖非空文档引用。

`uq_fact_version_current` 是 `fact_version(fact_id)` 上的部分唯一索引，条件为
`confirm_status = 'confirmed'`，保证每个实例只有一条当前确认版本。
`uq_fact_version_no` 保证实例内版本号唯一。
`uq_fact_single_active` 是 `fact(owner_id, category, fact_key)` 上的部分唯一索引，
条件为 `status = 'active'` 且类别为 `academic`、`basic` 或 `other`，
保证单值类别同一事实键只有一条有效实例。

`ck_fact_language_key` 限制有效语言测试实例只能使用 `cet4`、`cet6`、`toefl` 与 `ielts`。已停用的历史实例可以保留其他语言键。

## 4. 状态与时间

| 对象 | 允许值 | 数据库保证 |
| :--- | :--- | :--- |
| 事项 | `draft`、`active`、`paused`、`archived`、`cancelled` | 枚举；归档时间与状态一致 |
| 来源 | `active`、`withdrawn`、`invalid` | 枚举；与自动检查状态分列 |
| 要求 | `extracted`、`checked`、`to_review`、`rejected` | `checked` 与 `checked_at` 同步 |
| 候选计划 | `draft`、`pending`、`confirmed`、`rejected`、`expired` | `confirmed_at` 仅确认；`expired_at` 仅过期 |
| 任务 | `pending`、`ready`、`in_progress`、`blocked`、`done`、`cancelled` | `done` 与完成证据同步 |
| 个人事实实例 | `active`、`revoked` | 停用时间与状态同步 |
| 个人事实版本 | `draft`、`confirmed`、`superseded`、`revoked` | 当前确认版本唯一；`confirmed`/`superseded` 与确认时间同步；`superseded` 与替代时间同步 |
| 模型事实访问常驻授权 | `active`、`revoked` | 同用户至多一条 `active`；`revoked` 与撤回时间同步 |
| 模型事实访问临时同意 | `active`、`used`、`expired`、`revoked` | `active` 时绑定标识与使用时间为空；`used` 时两者非空；`expired`、`revoked` 时两者为空；同一用户同一运行至多一份 |

期限精度：

- `official_deadline_date` 保存日期型官方期限；
- `official_deadline_at` 保存带时刻的官方期限；
- `suggested_date` 保存个人建议准备日；
- `due_at` 保存任务执行时刻，仅在有确定时刻时填写。

## 5. 行级安全

启用 RLS 的表：`matter`、`requirement`、`candidate_plan`、`candidate_plan_item`、
`candidate_plan_item_source`、`candidate_plan_decision`、`task`、`task_status_event`、`requirement_self_check`、
`matter_source`、`agent_run`、`fact`、`fact_document`、`fact_version`、`model_fact_access_consent`、`model_fact_access_grant`、
`retrieval_run`、`retrieval_item`、`chat_conversation`、`chat_message`、`chat_action`。

策略条件：

```sql
workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
```

`fact` 按用户归属过滤，条件为事实所有者等于当前工作区所有者：

```sql
owner_id = (
    SELECT w.owner_id FROM core.workspace w
    WHERE w.id = current_setting('app.current_workspace_id', true)::uuid
)
```

`fact_document` 与 `fact` 使用相同的所有者条件。`fact_version` 要求所属事实对当前工作区可见：

```sql
EXISTS (
    SELECT 1 FROM core.fact f WHERE f.fact_id = fact_version.fact_id
)
```

`model_fact_access_consent` 与 `model_fact_access_grant` 按用户归属过滤，同时核对记录中的所有者与工作区：

```sql
workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
AND EXISTS (
    SELECT 1
    FROM core.workspace w
    WHERE w.id = model_fact_access_consent.workspace_id
      AND w.owner_id = model_fact_access_consent.owner_id
)
```

`model_fact_access_grant` 使用同一策略结构，表名替换为 `model_fact_access_grant`。

`retrieval_run` 通过所属事项的工作区过滤；`retrieval_item` 通过所属运行过滤。来源刷新记录、官方站点清单与中心索引同步状态为系统运行数据，不启用 RLS。

`chat_conversation` 要求工作区匹配，且工作区所有者等于会话所有者：

```sql
workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid
AND EXISTS (
    SELECT 1
    FROM core.workspace w
    WHERE w.id = chat_conversation.workspace_id
      AND w.owner_id = chat_conversation.owner_id
)
```

`chat_message` 与 `chat_action` 通过所属会话的工作区过滤。会话、消息与操作的读写同时校验记录所有者。

会话变量未设置时策略不匹配任何行。应用使用非所有者角色连接；表所有者绕过 RLS。
`source`、`snapshot`、`evidence` 为共享层。应用角色可登记来源、追加快照与证据，
快照与证据写入后不可修改。账户与会话表授予认证所需的列权限；密码只保存 Argon2id
摘要，会话只保存令牌的 SHA-256 摘要，业务响应不返回这两类摘要。
`login_throttle` 为服务级共享表，不启用 RLS；桶键只保存 IP 网段或邮箱摘要，供认证层跨账户计数。

账户会话解析出当前账户及其个人工作区，业务事务据此设置 `app.current_workspace_id`。
RLS 是纵深防御，共享应用角色仍可设置会话变量，不能独立承担多租户隔离；认证层是
工作区标识的唯一来源，服务端同时校验事项归属与记录所有者。

## 6. 迁移与初始化

### 6.1 迁移文件

| 编号 | 内容 |
| :--- | :--- |
| `0001` | `core`、`ops` 模式与 8 个枚举 |
| `0002` | 用户、工作区、事项类型、模板版本、事项 |
| `0003` | 来源、快照 |
| `0004` | 要求、证据 |
| `0005` | 候选计划、计划项、计划决定、计划项来源、任务 |
| `0006` | 3 个查询视图 |
| `0007` | 事项聚合的 RLS 策略 |
| `0008` | 计划决定与计划项来源的 RLS 策略 |
| `0009` | 要求自查结果表及其 RLS 策略 |
| `0010` | 事项来源关联、Agent 运行检查点及其 RLS 策略 |
| `0011` | 个人事实表、当前版本唯一索引及其 RLS 策略 |
| `0012` | 个人事实事项归属、事项内版本与当前记录唯一索引、RLS 策略调整 |
| `0013` | 模型传输同意表、活动记录唯一索引及其 RLS 策略 |
| `0014` | 模型传输同意表的应用角色授权 |
| `0015` | 模型传输同意改为用户级全局同意，重建表、唯一索引、RLS 策略与应用角色授权 |
| `0016` | 管理员角色、服务端登录会话、工作区回填、中断运行标记函数与账户表授权 |
| `0017` | 登录限流与临时锁定计数表、过期索引与应用角色授权 |
| `0018` | 用户自助编辑账户资料的列授权 |
| `0019` | 用户级个人事实实例与版本表、单值类别唯一索引、RLS 策略、旧数据回填与应用角色授权 |
| `0020` | 政治面貌类别、单值类别唯一索引重建 |
| `0021` | 删除事实版本的统计范围与生效日期列 |
| `0022` | 基本信息类别、政治面貌并入 `basic`、单值类别唯一索引重建与版本指纹重算 |
| `0023` | 删除模型传输同意表；新增模型事实访问常驻授权与临时同意表、唯一索引、RLS 策略与应用角色授权 |
| `0024` | 语言测试只保留固定键；停用已有自定义语言测试实例并增加语言键约束 |
| `0025` | 学业事实拆分为课程数与课程成绩字段，合并历史版本 |
| `0026` | 事项材料、版本、导出件与草拟操作表，RLS 策略与应用角色授权 |
| `0027` | 候选计划级缺口列、数组约束与列注释 |
| `0028` | 任务状态默认值移除、既有任务按依赖回填、状态事件表、RLS 策略与应用角色授权 |
| `0029` | 来源发现运行与候选、来源刷新批次与项、官方站点与入口、`source.origin`、`matter.patrol_enabled`、概览视图与 RLS 策略 |
| `0030` | 官方站点中心索引标识、学校别名、来源与本地启停覆盖、入口用途、中心索引同步状态表与授权 |
| `0031` | 账户头像版本列与应用角色列授权 |
| `0032` | 助手会话、消息与待确认操作表，RLS 策略与应用角色授权 |
| `0033` | 推荐信类别、电子文档表与版本文档引用，索引、RLS 策略与应用角色授权 |

### 6.2 执行规则

- 迁移文件按编号执行。首次生产发布后只追加，不修改已执行文件。
- 每个文件单独事务；成功后写入 `ops.schema_version`，包含 SHA-256 与执行耗时。
- 重复执行时跳过已应用版本；校验和不一致时退出码 2。首次生产发布前整理已执行迁移的注释时，所有执行过这些迁移的数据库须重建。
- 迁移在创建业务表后向已存在的 `offerpilot_app` 授予所需表权限；`db/dev/roles.sql` 负责首次创建角色并授予当前全部业务表权限。
- 已部署环境执行 `db/migrate.py migrate` 即可获得新表权限，不需要在迁移后重跑角色脚本。
- 数据库存在当前目录没有的版本时退出码 2。
- migrations 目录为空或不存在时退出码 2。
- `status` 发现校验和漂移或缺失文件时退出码 1。
- `migrate --dry-run` 不创建任何数据库对象。
- 迁移期间持有 advisory lock，避免并发执行。
- 种子脚本使用 `ON CONFLICT`，可重复执行。

### 6.3 从空库初始化

```bash
cd backend
uv sync
export DATABASE_URL='postgresql://postgres:postgres@127.0.0.1:5432/offerpilot'
uv run python db/migrate.py migrate
uv run python db/migrate.py seed
uv run python db/migrate.py status
```

Docker：

```bash
cd backend/db
docker compose up -d --wait
```

本机 PostgreSQL：

```bash
createdb offerpilot
export DATABASE_URL='postgresql://postgres@127.0.0.1:5432/offerpilot'
```

演示数据：

```bash
cd backend
uv run python db/migrate.py seed --demo
```

运行环境：Python 3.13。

## 7. 验证

环境：PostgreSQL 16.16、Python 3.13、psycopg 3.3.9。

```text
空库迁移：17 个全部成功
重复迁移：17 个全部跳过
参考数据与演示数据：成功
表数量：22（21 张业务表 + schema_version）
视图数量：3
Schema 集成测试：14 个通过
```

覆盖场景：事项持久化与重读、约束拒绝、来源与证据链、计划项来源、
拒绝不创建任务、确认创建任务、`op_id` 重放、同一计划项任务唯一、
未确认计划禁止写任务、完成证据、跨工作区 RLS、级联删除、
计划状态时间约束、计划项冻结与依赖、快照不可变、决定与操作者校验、
事实当前版本唯一、版本号唯一、状态时间约束与事实 RLS。

运行命令：

```bash
cd backend
uv sync
export PGTEST_ADMIN_DSN='postgresql://postgres@127.0.0.1:5432/postgres'
uv run python db/tests/test_schema.py -v
```

## 8. 已知限制

1. 账户范围包含注册、登录、会话、角色、管理员账户管理与登录限流；不提供邮件验证、找回密码、MFA 与管理员操作审计。
2. RLS 作为纵深防御，不独立承担多租户隔离；共享应用角色仍可设置会话变量，认证层与业务服务同时校验归属。
3. 不提供 down 迁移；回滚使用迁移前快照或新增反向迁移。
4. 阶段、四态评估、来源缺口、收件箱、审计日志、个人材料在后续迁移中补充。
