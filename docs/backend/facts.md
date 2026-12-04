# 个人事实接口

| 项目 | 内容 |
| :--- | :--- |
| 接口前缀 | `/api/v1` |
| 数据格式 | JSON，UTF-8 |
| 适用范围 | 多用户后端 |
| 业务契约 | [`api.md`](api.md) |
| 数据库迁移 | `0019_user_level_fact.sql`、`0020_political_status_fact.sql`、`0021_remove_fact_scope_dates.sql`、`0022_basic_info_fact.sql`、`0024_remove_custom_language_fact.sql`、`0025_academic_fact_fields.sql`、`0033_recommendation_letter_fact.sql` |

## 1. 范围与约束

个人事实是用户级档案。事实归属于账户，同一用户的全部有效事实对本人全部事项可用，不按事项授权，也不在事项之间复制。事项运行所需的其余字段可以通过 Agent 运行的 `confirmed_facts` 传入，这类字段不形成事实档案。

事实按类别组织，同一类别下可以有多条实例。类别分为两类：

| 类别 | 中文名称 | 单值约束 | 标题 |
| :--- | :--- | :--- | :--- |
| `basic` | 基本信息 | 同一事实键一条有效实例 | 不允许 |
| `academic` | 学业表现 | 同一事实键一条有效实例 | 不允许 |
| `language` | 语言测试 | 同一事实键可有多条有效实例 | 可选 |
| `certificate` | 证书 | 可有多条有效实例 | 必填 |
| `competition` | 竞赛 | 可有多条有效实例 | 必填 |
| `experience` | 个人经历 | 可有多条有效实例 | 必填 |
| `recommendation` | 推荐信 | 可有多条有效实例 | 不允许 |
| `other` | 其他 | 同一事实键一条有效实例 | 可选 |

单值类别由数据库部分唯一索引保证：`(owner_id, category, fact_key)` 在 `status = 'active'` 且类别为 `basic`、`academic` 或 `other` 时唯一。多实例类别不限制同一事实键的实例数量，每个实例各自维护版本。

### 1.1 事实与版本

`core.fact` 保存事实实例，`core.fact_version` 保存实例的版本。一个实例同时只有一条 `confirmed` 版本，历史版本保留为 `superseded`。停用实例写入 `status = 'revoked'` 与 `revoked_at`，其版本保留，但不再出现在当前事实列表中。

- 事实身份由 `fact_id`、`category` 与 `fact_key` 确定，`title` 属于实例属性。
- 修改值或标题会产生新版本。
- 停用无法撤销，需要重新录入时新建实例。
- 不提供草稿、事项级事实和跨账户事实。

### 1.2 与事项的关系

事项不拥有事实。Agent 运行读取当前用户全部有效事实，规则评估从对应事实键的全部实例中选择满足条件的取值。事实目录按类别与事实键各返回一条记录；多实例类别的目录 `title` 为 `null`，规则评估使用各实例自己的标题。候选计划的 `basis_input.confirmed_facts` 记录本次运行使用的事实条目：

```json
{
  "fact_key": "gpa.rank",
  "fact_id": "d0000000-0000-4000-8000-000000000001",
  "version_no": 2,
  "value_hash": "b1e4c7d9a0f2c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3"
}
```

候选依据记录要求引用的持久化事实，包括派生键对应的来源键，以及相对时限和通知时限规则引用的接收、截止与操作时点。若规则引用的时点保存在“其他”事实中，同样记录该实例及其版本。已注册依赖及要求明确声明的自定义事实依赖没有有效实例时，记录该 `fact_key`，将 `fact_id`、`version_no` 与 `value_hash` 置为 `null`。候选计划读取与确认时会重新核对已记录的依赖；事实增补、版本变化或停用均可改变依据指纹。确认时若依据已变，计划转为 `expired`，返回 `409 basis_changed`。

### 1.3 资源路径

| 方法 | 路径 | 用途 |
| :--- | :--- | :--- |
| `POST` | `/api/v1/facts` | 新建事实实例与版本 1 |
| `GET` | `/api/v1/facts` | 读取当前用户全部有效事实，可按类别筛选 |
| `GET` | `/api/v1/facts/{fact_id}` | 读取单个实例、当前版本与版本历史 |
| `PUT` | `/api/v1/facts/{fact_id}` | 为现有实例写入新版本 |
| `DELETE` | `/api/v1/facts/{fact_id}` | 停用实例 |
| `POST` | `/api/v1/fact-documents` | 上传推荐信电子文档 |
| `GET` | `/api/v1/fact-documents/{document_id}` | 读取电子文档 |
| `DELETE` | `/api/v1/fact-documents/{document_id}` | 删除未被任何事实版本引用的电子文档 |

路径不包含 `matter_id`。服务端按当前登录账户读取和写入事实，行级安全策略要求事实所有者等于当前工作区所有者。

## 2. 类别与事实键

`fact_key` 使用 `^[a-z][a-z0-9_.]{0,63}$`。注册键由后端固定；`other` 类别接受符合格式的自定义键。

| 类别 | 事实键 | 说明 |
| :--- | :--- | :--- |
| `basic` | `name` | 姓名 |
| `basic` | `gender` | 性别，取 `male` 或 `female` |
| `basic` | `birth_date` | 出生日期，页面按当天计算周岁 |
| `basic` | `school` | 院校 |
| `basic` | `major` | 专业 |
| `basic` | `enrollment_year` | 入学年份 |
| `basic` | `graduation_year` | 毕业年份 |
| `basic` | `political_status` | 政治面貌，取值使用 GB/T 4762-1984 的 `01` 至 `13` |
| `academic` | `gpa.score` | 4.0 制 GPA |
| `academic` | `gpa.rank` | 排名名次或百分位 |
| `academic` | `makeup_or_repeat_courses` | 补考／重修课程数，取两类门数之和 |
| `academic` | `non_graduation_year_credits_completed` | 已修完除毕业年级外的应修学分 |
| `language` | `cet4`、`cet6` | CET-4、CET-6 分数 |
| `language` | `toefl` | TOEFL 分数 |
| `language` | `ielts` | IELTS 总分 |
| `certificate` | `cert` | 证书名称与等级 |
| `competition` | `comp` | 竞赛名称与等级 |
| `experience` | `experience` | 个人经历，值包含经历类型与起止时间 |
| `recommendation` | `letters` | 推荐信，值包含推荐人与电子文档 |
| `other` | 自定义键 | 单值兜底事实 |

`language` 只接受 `cet4`、`cet6`、`toefl` 与 `ielts` 四个固定键。`other` 的自定义键不得与注册键重名；已停用的 `makeup_courses` 与 `repeat_courses` 也不得作为新的自定义键。`certificate`、`competition`、`experience` 与 `recommendation` 只接受固定键。`basic` 只接受八个固定键，`academic` 只接受四个固定键。

### 2.1 派生事实键

以下键由后端从已保存事实计算，不能直接保存：

| 派生键 | 来源 | 规则 |
| :--- | :--- | :--- |
| `experience.research` | `experience` | 经历类型为 `research` 的实例 |
| `experience.internship` | `experience` | 经历类型为 `internship` 的实例 |
| `experience.volunteer` | `experience` | 经历类型为 `volunteer` 的实例 |
| `experience.club` | `experience` | 经历类型为 `club` 的实例 |
| `experience.student_work` | `experience` | 经历类型为 `student_work` 的实例 |
| `experience.other` | `experience` | 经历类型为 `other` 的实例 |

经历类别没有对应类型的实例时，`experience.<kind>` 没有取值。

依据指纹只记录持久化键。派生键在读取时展开为来源键，来源键的版本变化同样改变指纹。

## 3. 事实对象

```json
{
  "fact_id": "d0000000-0000-4000-8000-000000000001",
  "version_id": "d0000000-0000-4000-8000-000000000002",
  "category": "academic",
  "fact_key": "gpa.rank",
  "title": null,
  "value": {
    "position": 5,
    "cohort_size": 120,
    "percentile": 4.1667
  },
  "value_text": "5/120",
  "trust_level": "self",
  "status": "active",
  "version_status": "confirmed",
  "version_no": 2,
  "value_hash": "b1e4c7d9a0f2c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3",
  "confirmed_at": "2026-09-09T01:00:00+00:00",
  "superseded_at": null,
  "revoked_at": null,
  "created_at": "2026-09-09T01:00:00+00:00"
}
```

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `fact_id` | UUID | 事实实例标识 |
| `version_id` | UUID | 版本标识 |
| `category` | string | 事实类别 |
| `fact_key` | string | 事实键 |
| `title` | string \| null | 实例标题，按类别规则必填或可选 |
| `value` | object | 规范化后的 `value_json` |
| `value_text` | string | 服务端生成的展示文本 |
| `trust_level` | string | 固定为 `self` |
| `status` | string | 实例状态：`active` 或 `revoked` |
| `version_status` | string | 版本状态：`confirmed`、`superseded`、`draft` 或 `revoked` |
| `version_no` | integer | 实例内递增，从 1 开始 |
| `value_hash` | string | 规范化事实内容的 SHA-256 |
| `confirmed_at` | timestamptz \| null | 确认时间 |
| `superseded_at` | timestamptz \| null | 被替代时间 |
| `revoked_at` | timestamptz \| null | 实例停用时间 |
| `created_at` | timestamptz | 版本创建时间 |

当前事实列表只返回 `status = 'active'` 且 `version_status = 'confirmed'` 的对象。

## 4. 值规范

### 4.1 基本信息

基本信息使用固定单值键。文本去除首尾空白后必须非空；姓名最长 60 字符，院校与专业最长 120 字符。

| 事实键 | 请求值 | 约束 | `value_text` | Agent 取值 |
| :--- | :--- | :--- | :--- | :--- |
| `name` | `{"value": "测试姓名"}` | 非空，最长 60 字符 | `测试姓名` | `测试姓名` |
| `gender` | `{"code": "male"}` | `male` 或 `female` | `男` | `男` |
| `birth_date` | `{"date": "2000-01-02"}` | `YYYY-MM-DD`，1900—2100 年，不晚于后端业务时区的当天 | `2000-01-02` | `2000-01-02` |
| `school` | `{"value": "福州大学"}` | 非空，最长 120 字符 | `福州大学` | `福州大学` |
| `major` | `{"value": "计算机科学与技术"}` | 非空，最长 120 字符 | `计算机科学与技术` | `计算机科学与技术` |
| `enrollment_year` | `{"year": 2022}` | 1900—2100 的整数 | `2022 年` | `2022` |
| `graduation_year` | `{"year": 2026}` | 1900—2100 的整数 | `2026 年` | `2026` |
| `political_status` | `{"code": "01"}` | GB/T 4762-1984 的 `01` 至 `13` | `中共党员` | `中共党员` |

`gender` 的 `value_text` 与 Agent 取值分别为 `男`、`女`。`birth_date` 保存出生日期，页面按当天计算周岁并在表单中显示。政治面貌使用 GB/T 4762-1984 的 13 类代码：

| 代码 | `value_text` |
| :--- | :--- |
| `01` | 中共党员 |
| `02` | 中共预备党员 |
| `03` | 共青团员 |
| `04` | 民革会员 |
| `05` | 民盟盟员 |
| `06` | 民建会员 |
| `07` | 民进会员 |
| `08` | 农工党党员 |
| `09` | 致公党党员 |
| `10` | 九三学社社员 |
| `11` | 台盟盟员 |
| `12` | 无党派人士 |
| `13` | 群众 |

`code` 必须是上述 13 个字符串之一，其他取值返回 `invalid_political_status`。

### 4.2 学业表现

`gpa.rank` 接受两种互斥写法。

| 写法 | 示例 | 约束 |
| :--- | :--- | :--- |
| 名次与人数 | `{"position": 5, "cohort_size": 120}` | 两者均为正整数，`1 <= position <= cohort_size` |
| 百分位 | `{"percentile": 4.2}` | 大于 0 且不大于 100 |

百分位表示排名位于前百分之多少，数值越小越靠前。名次写法按 `position / cohort_size * 100` 计算，四舍五入保留 4 位小数。规范化后的 `value` 始终包含 `position`、`cohort_size` 与 `percentile`，不适用的键为 `null`。

`gpa.score` 使用 4.0 制：

| 请求值 | 约束 | `value` | `value_text` |
| :--- | :--- | :--- | :--- |
| `{"value": 3.72}` | 0 到 4.0 的数值，保留 2 位小数 | `{"value": 3.72, "scale": 4.0}` | `3.72/4.0` |

`makeup_or_repeat_courses` 使用非负整数。门数为补考门数与重修门数之和，两类都没有时填 `0`。字段不记录具体课程。

| 事实键 | 请求值及规范化后的 `value` | `value_text` | Agent 取值 |
| :--- | :--- | :--- | :--- |
| `makeup_or_repeat_courses` | `{"count": 2}` | `补考／重修 2 门` | `2` |
| `non_graduation_year_credits_completed` | `{"value": true}` | `是` | `true` |
| `non_graduation_year_credits_completed` | `{"value": false}` | `否` | `false` |

学分项仅对应“已修完除毕业年级外的应修学分”。未填写时没有有效事实；规则需要 `true` 时，已确认的 `false` 判定为不符合。`all_required_credits` 继续用于要求修满全部应修学分的条件。

### 4.3 语言测试

语言测试只接受四个固定值形状：

| 事实键 | 请求值 | 约束 | `value_text` | Agent 取值 |
| :--- | :--- | :--- | :--- | :--- |
| `cet4` | `{"score": 500}` | 0—710 的整数 | `CET-4 500` | `500` |
| `cet6` | `{"score": 580}` | 0—710 的整数 | `CET-6 580` | `580` |
| `toefl` | `{"score": 105}` | 0—120 的整数 | `TOEFL 105` | `105` |
| `ielts` | `{"overall": 7.5}` | 0—9 的数值，保留 1 位小数 | `IELTS 7.5` | `7.5` |

其他语言测试不使用 `language` 类别；如需作为通用条件保存，使用 `other` 类别。以 `language` 类别提交自定义键返回 `422 unsupported_fact_key`。

### 4.4 证书与竞赛

```json
{
  "title": "全国大学生数学建模竞赛",
  "value": {
    "level": "国家级一等奖"
  }
}
```

`level` 去除首尾空白后必须非空，最长 32 字符。`value_text` 为 `{名称} {level}`，Agent 取值为等级文本。规则可以按 `title` 子串筛选实例，再比较等级。历史实例可保留空标题；按名称核对时，若没有完整匹配且无标题实例的等级未被排除，结论为 `needs_user_review`。更新实例须填写实际名称。

### 4.5 个人经历

```json
{
  "title": "校级科研训练",
  "value": {
    "kind": "research",
    "organization": "计算机学院",
    "role": "成员",
    "start_date": "2025-09-01",
    "end_date": "2026-06-30",
    "ongoing": false,
    "description": "参与图神经网络项目",
    "outcome": "校级优秀结项",
    "hours": 120
  }
}
```

| 字段 | 必填 | 约束 |
| :--- | :--- | :--- |
| `kind` | 是 | `research`、`internship`、`volunteer`、`club`、`student_work`、`other` |
| `organization` | 否 | 最长 120 字符 |
| `role` | 否 | 最长 120 字符 |
| `start_date` | 是 | `YYYY-MM-DD` |
| `end_date` | 否 | `ongoing` 为 `false` 时必填，且不得早于开始日期 |
| `ongoing` | 否 | 布尔值，默认 `false`；为 `true` 时不得提供 `end_date` |
| `description` | 否 | 最长 2000 字符 |
| `outcome` | 否 | 最长 500 字符 |
| `hours` | 否 | 0 到 100000 的数值，保留 1 位小数 |

进行中的经历按当前日期计算月数。月数按实际天数除以 30.4375 计算。

### 4.6 其他

`other` 的值只能是布尔、数值或字符串：

```json
{
  "value": {
    "value": "福州大学"
  }
}
```

字符串去除首尾空白后必须非空，最长 500 字符。Agent 取值为原始值。

### 4.7 推荐信

一条推荐信事实对应一位推荐人的一封电子文档。页面先上传电子文档，再以 `document_id` 引用；服务端按文档记录回填展示元数据。

| 字段 | 必填 | 约束 |
| :--- | :--- | :--- |
| `recommender` | 是 | 去除首尾空白后非空，最长 60 字符 |
| `rank` | 否 | 职称，最长 32 字符 |
| `organization` | 否 | 单位，最长 120 字符 |
| `signed_date` | 否 | `YYYY-MM-DD`，1900—2100 年 |
| `document` | 是 | `{"document_id": "<uuid>"}`，文档须属于当前用户 |

请求示例：

```json
{
  "category": "recommendation",
  "fact_key": "letters",
  "title": null,
  "value": {
    "recommender": "张教授",
    "rank": "教授",
    "organization": "示例大学",
    "signed_date": "2026-09-01",
    "document": {
      "document_id": "e0000000-0000-4000-8000-000000000001"
    }
  }
}
```

规范化后的 `value.document` 包含 `document_id`、`filename`、`content_type`、`byte_size` 与 `content_hash`，由服务端按上传记录回填。`value_text` 为 `推荐人：张教授（教授，示例大学，2026-09-01）`，括号内只包含已填写的可选项。

Agent 取值为：

```json
{
  "alias": "张教授",
  "rank": "教授",
  "organization": "示例大学",
  "signed_date": "2026-09-01",
  "letter_present": true
}
```

推荐信类别不保存职称资格、出具单位印章、手写签名与学科相关性等要求级属性。规则需要这些属性时返回 `needs_user_review`，由用户核对纸质或扫描件后处理。

### 4.8 `value_hash`

`value_hash` 对以下对象做规范化 JSON 编码后计算 SHA-256：

```json
{
  "category": "academic",
  "fact_key": "gpa.rank",
  "title": null,
  "value_json": {
    "position": 5,
    "cohort_size": 120,
    "percentile": 4.1667
  },
  "value_text": "5/120"
}
```

对象键按字典序排列，`title` 缺失时使用显式 `null`，以 UTF-8 紧凑 JSON 编码。

## 5. 新建事实

`POST /api/v1/facts`

请求体：

| 字段 | 类型 | 必填 | 约束 |
| :--- | :--- | :--- | :--- |
| `category` | string | 是 | `basic`、`academic`、`language`、`certificate`、`competition`、`experience`、`other` |
| `fact_key` | string | 是 | 固定键或符合格式的自由键 |
| `title` | string | 否 | 按类别必填或可选，最长 120 字符 |
| `value` | object | 是 | 由类别与事实键的规范化规则校验 |

示例：

```json
{
  "category": "certificate",
  "fact_key": "cert",
  "title": "全国计算机等级考试",
  "value": {
    "level": "二级"
  }
}
```

响应 `201`：

```json
{
  "fact": {
    "fact_id": "d0000000-0000-4000-8000-000000000001",
    "version_id": "d0000000-0000-4000-8000-000000000002",
    "category": "certificate",
    "fact_key": "cert",
    "title": "全国计算机等级考试",
    "value": {
      "level": "二级"
    },
    "value_text": "全国计算机等级考试 二级",
    "trust_level": "self",
    "status": "active",
    "version_status": "confirmed",
    "version_no": 1,
    "value_hash": "…",
    "confirmed_at": "2026-09-09T01:00:00+00:00",
    "superseded_at": null,
    "revoked_at": null,
    "created_at": "2026-09-09T01:00:00+00:00"
  },
  "created": true,
  "affected_plans": [],
  "affected_matters": []
}
```

单值类别中，同一事实键已有有效实例时返回 `409 fact_key_occupied`。多实例类别允许重复键，同一键的多条实例依靠 `fact_id` 区分。

## 6. 更新事实

`PUT /api/v1/facts/{fact_id}`

请求体与新建相同。`category` 与 `fact_key` 必须与实例一致，否则返回 `422 fact_identity_mismatch`。已停用实例返回 `409 fact_revoked`。

- 值与标题全部相同时返回当前事实，`created` 为 `false`，不新增版本。
- 任一项变化时写入 `version_no = 当前最大版本 + 1`，旧 `confirmed` 版本转为 `superseded`。
- 同一实例同时只有一条 `confirmed` 版本，由部分唯一索引保证。
- 事实写入与候选依据校验共用工作区级事务锁；同一工作区的事实写入串行执行。

响应 `200` 的结构与新建相同，`created` 表示是否新增版本。

## 7. 读取事实

### 7.1 读取当前事实列表

`GET /api/v1/facts`

可选查询参数 `category`，取值不在注册类别内时返回 `422 unsupported_fact_category`，`details.supported_categories` 列出当前类别。

```json
{
  "facts": [
    {
      "fact_id": "d0000000-0000-4000-8000-000000000001",
      "version_id": "d0000000-0000-4000-8000-000000000002",
      "category": "academic",
      "fact_key": "gpa.rank",
      "title": null,
      "value": {
        "position": 5,
        "cohort_size": 120,
        "percentile": 4.1667
      },
      "value_text": "5/120",
            "trust_level": "self",
      "status": "active",
      "version_status": "confirmed",
      "version_no": 1,
      "value_hash": "b1e4c7d9a0f2c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3",
      "confirmed_at": "2026-09-09T01:00:00+00:00",
      "superseded_at": null,
      "revoked_at": null,
      "created_at": "2026-09-09T01:00:00+00:00"
    }
  ]
}
```

结果按 `fact_key`、`fact_id` 排序。没有有效事实时返回空数组。

### 7.2 读取单个事实

`GET /api/v1/facts/{fact_id}`

```json
{
  "fact": {
    "fact_id": "d0000000-0000-4000-8000-000000000001",
    "version_id": "d0000000-0000-4000-8000-000000000003",
    "category": "language",
    "fact_key": "ielts",
    "title": null,
    "value": {
      "overall": 7.5
    },
    "value_text": "IELTS 7.5",
    "trust_level": "self",
    "status": "active",
    "version_status": "confirmed",
    "version_no": 2,
    "value_hash": "…",
    "confirmed_at": "2026-09-09T01:00:00+00:00",
    "superseded_at": null,
    "revoked_at": null,
    "created_at": "2026-09-09T01:00:00+00:00"
  },
  "instance": {
    "fact_id": "d0000000-0000-4000-8000-000000000001",
    "category": "language",
    "fact_key": "ielts",
    "title": null,
    "status": "active",
    "revoked_at": null
  },
  "versions": [
    {
      "fact_id": "d0000000-0000-4000-8000-000000000001",
      "version_id": "d0000000-0000-4000-8000-000000000003",
      "category": "language",
      "fact_key": "ielts",
      "title": null,
      "value": {
        "overall": 7.5
      },
      "value_text": "IELTS 7.5",
            "trust_level": "self",
      "status": "active",
      "version_status": "confirmed",
      "version_no": 2,
      "value_hash": "…",
      "confirmed_at": "2026-09-09T01:00:00+00:00",
      "superseded_at": null,
      "revoked_at": null,
      "created_at": "2026-09-09T01:00:00+00:00"
    },
    {
      "fact_id": "d0000000-0000-4000-8000-000000000001",
      "version_id": "d0000000-0000-4000-8000-000000000002",
      "category": "language",
      "fact_key": "ielts",
      "title": null,
      "value": {
        "overall": 7.0
      },
      "value_text": "IELTS 7.0",
            "trust_level": "self",
      "status": "active",
      "version_status": "superseded",
      "version_no": 1,
      "value_hash": "…",
      "confirmed_at": "2026-09-08T01:00:00+00:00",
      "superseded_at": "2026-09-09T01:00:00+00:00",
      "revoked_at": null,
      "created_at": "2026-09-08T01:00:00+00:00"
    }
  ]
}
```

`fact` 为当前确认版本；实例已停用时仍然返回停用前的当前版本。`versions` 按 `version_no` 倒序排列。事实不存在或不属于当前用户时返回 `404 fact_not_found`。

## 8. 电子文档

推荐信电子文档单独保存，事实版本通过 `document_id` 引用。上传与删除只作用于当前用户；文件存放在应用私有目录，不通过静态站点直接暴露。

### 8.1 上传

`POST /api/v1/fact-documents`

请求为 `multipart/form-data`，字段 `file` 必填。支持 PDF、DOCX、PNG、JPEG 与 WebP，单个文件不超过 20 MB。服务端按文件内容识别类型；扩展名只用于生成存储键与下载文件名，不作为类型依据。DOCX 必须包含 `[Content_Types].xml` 与 `word/document.xml`，带宏文档拒绝上传。

响应 `201`：

```json
{
  "document": {
    "document_id": "e0000000-0000-4000-8000-000000000001",
    "filename": "推荐信.pdf",
    "content_type": "application/pdf",
    "byte_size": 284160,
    "content_hash": "b1e4c7d9a0f2c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3",
    "created_at": "2026-09-09T01:00:00+00:00"
  }
}
```

文件名去除路径与不可打印字符，最长 200 字符；无法得到有效名称时使用 `document.{扩展名}`。`content_hash` 为文件内容的 SHA-256。

上传的文档在首次被事实版本引用前属于未引用状态。新建推荐信或写入新版本时，服务端核对 `document_id` 属于当前用户，并把文档元数据写入 `value.document`。

### 8.2 读取

`GET /api/v1/fact-documents/{document_id}`

默认以 `inline` 返回，查询参数 `download=true` 时以 `attachment` 返回。响应头包含 `ETag`、`Cache-Control: private, no-store` 与 `X-Content-Type-Options: nosniff`。文档不存在或不属于当前用户时返回 `404 fact_document_not_found`。

### 8.3 删除

`DELETE /api/v1/fact-documents/{document_id}`

该接口用于清理尚未被任何事实版本引用的上传文件，成功返回 `204`。文档已被任一事实版本引用时返回 `409 fact_document_in_use`。推荐信更新会保留旧版本引用，因此历史版本的电子文档不随更新删除。

### 8.4 存储

电子文档写入 `OFFERPILOT_FACT_DOCUMENT_DIR`，对象键为 `{user_id}/{document_id}{扩展名}`。元数据保存在 `core.fact_document`，事实版本以 `document_id` 外键引用。删除事实实例不会删除历史文档；未引用文档由用户或运维按 `DELETE` 接口清理。

## 9. 停用事实

`DELETE /api/v1/facts/{fact_id}`

响应 `200`：

```json
{
  "fact": {
    "fact_id": "d0000000-0000-4000-8000-000000000001",
    "version_id": "d0000000-0000-4000-8000-000000000002",
    "category": "certificate",
    "fact_key": "cert",
    "title": "全国计算机等级考试",
    "value": {
      "level": "二级"
    },
    "value_text": "全国计算机等级考试 二级",
    "trust_level": "self",
    "status": "revoked",
    "version_status": "confirmed",
    "version_no": 1,
    "value_hash": "…",
    "confirmed_at": "2026-09-09T01:00:00+00:00",
    "superseded_at": null,
    "revoked_at": "2026-09-20T01:00:00+00:00",
    "created_at": "2026-09-09T01:00:00+00:00"
  },
  "created": false,
  "affected_plans": [],
  "affected_matters": []
}
```

重复停用返回当前结果，不改变 `revoked_at`。停用后该实例不再参与事实列表、Agent 运行或计划依据。已停用实例不能更新。

## 10. 受影响计划

写入或停用事实后，服务端扫描当前用户全部工作区中状态为 `pending` 的候选计划。

`affected_plans` 每项包含：

| 字段 | 说明 |
| :--- | :--- |
| `plan_id` | 候选计划标识 |
| `matter_id` | 计划所属事项 |
| `matter_goal` | 事项目标 |
| `version_no` | 计划版本号 |
| `changed_fact_keys` | 本次变化的事实键 |

`affected_matters` 每项包含 `matter_id`、`goal` 与 `plan_count`。

列入条件：

- 计划依据记录了同一 `fact_id`，但版本或内容指纹与当前版本不同。
- 计划依据记录了其他实例或没有记录该键，且该键属于计划的相关事实键。
- 事实停用，且计划依据记录了这个 `fact_id`。

该查询只返回列表，不修改计划状态、决定或任务。

### 10.1 相关事实键

计划的相关事实键由以下来源合并、展开派生键后去重：

- 事项下未拒绝要求的 `field_key`；
- 事项的 `requirement_self_check.missing_fields`；
- 计划依据中已经记录的事实键。

`current_fact_entries` 只保存持久化键。经历派生键展开为 `experience`；补考／重修合计与除毕业年级外的应修学分分别按各自的事实键和版本绑定。引用已停用的独立课程计数且依据发生变化的待审计划需重新分析。

### 10.2 依据状态

候选计划列表、详情和事项的 `latest_plan` 返回 `basis_status` 与 `stale_facts`。

| `basis_status` | 条件 |
| :--- | :--- |
| `current` | 计划为 `pending`，存在相关事实键，且所有事实条目与当前版本一致 |
| `stale` | 计划为 `pending`，且至少一个事实条目与当前版本不一致 |
| `not_applicable` | 计划不是 `pending`，或计划没有相关事实键 |

`stale_facts` 每项包含：

| 字段 | 说明 |
| :--- | :--- |
| `fact_key` | 事实键 |
| `fact_id` | 计划记录的事实实例；新增事实时为当前实例 |
| `title` | 实例标题 |
| `change` | `added`、`removed` 或 `version_changed` |
| `stored_version_no` | 计划记录的版本；没有记录时为 `null` |
| `current_version_no` | 当前版本；事实不可用时为 `null` |
| `current_fact_id` | 当前事实实例；事实不可用时为 `null` |

### 10.3 确认时失效

确认候选计划时，服务端在锁定事务内重新采集依据并计算指纹。指纹不一致时：

- 计划状态写为 `expired`，写入 `expired_at`；
- 不写计划决定与任务；
- 返回 `409 basis_changed`，`details` 包含当前依据指纹与 `stale_facts`。

## 11. Agent 运行

`POST /api/v1/matters/{matter_id}/agent-runs` 的 `confirmed_facts` 用于运行级字段。键属于注册事实键时返回 `422 managed_fact_key`，`details.fact_keys` 列出冲突键。

- 运行开始时读取当前用户全部有效事实，键集合为全部注册键与事项相关键的并集。
- 事实以候选列表形式传给规则评估：同一事实键的每条有效实例都是一个候选。
- 候选结构为 `{fact_id, title, value, value_text}`，`value` 来自类别渲染器。
- 派生键在读取时由后端计算。
- 运行开始时记录全部事实条目。发送个人事实与保存候选前校验当前版本；版本或指纹变化时停止运行，响应 `200` 的 `run.error.code` 为 `VERSION_CONFLICT`，`run.error.details.stale_facts` 列出差异。
- 其他用户的事实不参与读取、版本校验或依据指纹。

规则评估使用候选值：

- 单值条件使用该键的第一个候选。
- `any_of`、`any_minimum`、`materials` 等规则可以使用任一候选满足条件。
- 证书与竞赛条件可以携带 `title`，按名称与等级核对；缺少名称的历史实例按[证书与竞赛](#44-证书与竞赛)的规则处理。
- 个人经历使用 `experience` 规则，按 `kind`、`min_count`、`min_months`、`min_hours` 汇总。
- 推荐信使用 `letters` 规则，按推荐人去重统计合规份数；未记录的资格属性使结论转为待用户核对。

### 11.1 模型访问授权

规则自查在本地使用事实，不需要模型授权。事实内容进入外部模型请求需要当前用户的模型事实访问授权：

- 常驻授权开启时，当前用户全部有效事实可用于要求抽取、候选规划与材料草拟。
- 常驻授权关闭时，可为一次运行或一次材料草拟申请临时同意，绑定操作与事项，使用后失效。
- 未授权运行时仍读取事实完成本地自查，模型请求只包含公开来源、目标与公开范围。

运行响应中的 `fact_access_mode` 为 `none`、`standing` 或 `temporary`。要求抽取只发送事实键目录；候选规划发送事实键目录、要求引用的事实值与后端自查结果；材料草拟发送所选事实值。完整接口见[模型事实访问授权接口](model-fact-access-consent.md)。

## 12. 人员经历自查规则

`rule_kind = "experience"` 的 `rule_parameters`：

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `kind` | string | 无 | 必填，取值见经历类型 |
| `min_count` | number | 1 | 最少段数 |
| `min_months` | number | 0 | 最少累计月数 |
| `min_hours` | number | 0 | 最少累计时数 |

参数均为非负数值。三项全为 0 时按 `min_count = 1` 处理。

评估过程：

1. 没有 `kind` 匹配的 `experience` 候选时返回 `missing_info`，`missing_fields` 为相应的 `experience.<kind>`。其他类型的经历不参与该项判定。
2. 有匹配记录时只统计该类型的候选，按已录入信息判定。进行中的经历按当前日期计算月数；已结束经历按起止日期计算。有匹配记录的起止日期无效时返回 `needs_user_review`。
3. 时数未填写的经历不参与时数累计。
4. 三项阈值全部满足时为 `matched`。
5. 段数或月数未满足时为 `not_matched`。
6. 段数与月数满足、时数未满足且存在未填写时数的经历时为 `needs_user_review`。
7. 其余情况为 `not_matched`。

## 13. 推荐信自查规则

`rule_kind = "letters"` 的 `rule_parameters`：

| 参数 | 类型 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `min_distinct` | number | 1 | 至少需要的合规推荐人数量 |
| `accepted_ranks` | string[] | `[]` | 可接受的职称；为空时不按职称筛选 |
| `checks` | object | `{}` | 需要核对的资格属性 |
| `document_name` | string | `推荐信` | 缺失提示中使用的文档名称 |

`checks` 的键为 `discipline_related`、`proposed_supervisor`、`letter_present`、`hand_signed`、`unit_seal`，取值为布尔。个人事实只记录推荐人、职称、单位、签署日期与电子文档，`letter_present` 取 `true`；其余资格属性没有录入。

评估过程：

1. 读取 `letters` 的全部候选，以 `alias` 识别推荐人；缺少 `alias` 的候选不参与统计。
2. `accepted_ranks` 非空时，候选缺少 `rank` 记为待核对，职称不在列表内记为不符合。
3. 逐项核对 `checks`。候选属性与期望不一致时为不符合；个人事实未记录该属性时为待核对；全部一致时为符合。
4. 按推荐人去重统计符合要求的推荐信数量。
5. 数量不足且存在待核对推荐信时返回 `needs_user_review`，`reason` 说明合规推荐信缺口与缺少资格记录的份数，`missing_fields` 为空。
6. 数量不足且没有待核对推荐信时返回 `missing_info`，`missing_fields` 给出合规推荐信的缺口。
7. 数量达到 `min_distinct` 时返回 `matched`。

## 14. 错误

| HTTP | `code` | 说明 |
| :--- | :--- | :--- |
| 401 | `authentication_required` | 缺少有效登录会话 |
| 404 | `fact_not_found` | 事实不存在或不属于当前用户 |
| 409 | `fact_key_occupied` | 单值类别中同一事实键已有有效实例 |
| 409 | `fact_revoked` | 尝试更新已停用实例 |
| 409 | `version_conflict` | Agent 运行期间事实版本变化；`details.stale_facts` 列出差异 |
| 409 | `basis_changed` | 确认计划时依据指纹变化；计划转为 `expired` |
| 422 | `unsupported_fact_category` | 类别未注册；`details.supported_categories` 列出当前类别 |
| 422 | `unsupported_fact_key` | 事实键格式非法、与注册键重名或不被类别支持 |
| 422 | `invalid_fact_title` | 标题缺失、过长或不被类别支持 |
| 422 | `invalid_fact_value` | 值不合法；`details.issues` 列出 `path`、`code`、`message` |
| 422 | `fact_identity_mismatch` | 更新时修改了 `category` 或 `fact_key` |
| 422 | `managed_fact_key` | Agent 运行的 `confirmed_facts` 包含注册事实键；`details.fact_keys` 列出冲突键 |
| 404 | `fact_document_not_found` | 电子文档不存在或不属于当前用户 |
| 409 | `fact_document_in_use` | 电子文档已被事实版本引用，不能删除 |
| 413 | `fact_document_too_large` | 电子文档超过 20 MB |
| 422 | `invalid_fact_document` | 电子文档为空、DOCX 结构无效或文件无法识别 |
| 422 | `unsupported_fact_document_format` | 电子文档格式不在支持范围；`details.allowed_types` 列出允许的类型 |

`invalid_fact_value` 示例：

```json
{
  "error": {
    "code": "invalid_fact_value",
    "message": "事实值不合法",
    "details": {
      "issues": [
        {
          "path": "value.position",
          "code": "greater_than_cohort",
          "message": "名次不得大于总人数"
        }
      ]
    }
  }
}
```

## 15. 数据模型

迁移至 `0033_recommendation_letter_fact.sql` 后的核心结构：

```sql
CREATE TABLE core.fact (
    fact_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id    uuid NOT NULL,
    category    varchar(32) NOT NULL,
    fact_key    varchar(64) NOT NULL,
    title       varchar(120),
    status      varchar(16) NOT NULL DEFAULT 'active',
    created_at  timestamptz NOT NULL DEFAULT now(),
    revoked_at  timestamptz,
    CONSTRAINT ck_fact_category CHECK (
        category IN (
            'basic', 'academic', 'language', 'certificate', 'competition',
            'experience', 'recommendation', 'other'
        )
    ),
    CONSTRAINT ck_fact_status CHECK (status IN ('active', 'revoked')),
    CONSTRAINT ck_fact_revoked CHECK (
        (status = 'active' AND revoked_at IS NULL)
        OR (status = 'revoked' AND revoked_at IS NOT NULL)
    ),
    CONSTRAINT ck_fact_key CHECK (fact_key ~ '^[a-z][a-z0-9_.]{0,63}$')
);

CREATE TABLE core.fact_document (
    document_id   uuid PRIMARY KEY,
    owner_id      uuid NOT NULL REFERENCES core.app_user (id) ON DELETE CASCADE,
    object_key    text NOT NULL,
    filename      text NOT NULL,
    content_type  varchar(100) NOT NULL,
    byte_size     integer NOT NULL,
    content_hash  char(64) NOT NULL,
    created_at    timestamptz NOT NULL
);

CREATE TABLE core.fact_version (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    fact_id         uuid NOT NULL,
    version_no      integer NOT NULL,
    value_text      text NOT NULL,
    value_json      jsonb NOT NULL DEFAULT '{}'::jsonb,
    value_hash      char(64) NOT NULL,
    document_id     uuid REFERENCES core.fact_document (document_id) ON DELETE RESTRICT,
    trust_level     varchar(16) NOT NULL DEFAULT 'self',
    confirm_status  core.fact_status NOT NULL,
    confirmed_at    timestamptz,
    superseded_at   timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX uq_fact_version_current
    ON core.fact_version (fact_id)
    WHERE confirm_status = 'confirmed';

CREATE UNIQUE INDEX uq_fact_single_active
    ON core.fact (owner_id, category, fact_key)
    WHERE status = 'active' AND category IN ('academic', 'basic', 'other');
```

完整列约束、索引与 RLS 策略见迁移文件。

### 15.1 迁移回填

迁移将 `0011` 至 `0018` 期间保存的事实迁入用户级档案：

| 原数据 | 迁移结果 |
| :--- | :--- |
| 学业表现（`gpa.rank`、`gpa.score`） | 按用户合并为一个实例，取最近确认版本 |
| 语言测试、证书、竞赛 | 按原事项拆分实例，事项不再决定可用范围 |
| `matter_id` 为空的用户级记录 | 一并迁入 |
| 证书、竞赛 | 事实键归一为 `cert`、`comp`，标题为空 |

迁移只处理 `confirmed` 与 `superseded` 版本。版本按时间顺序重新编号，非当前版本写为 `superseded`。没有当前确认版本的实例写为 `revoked`。

`0022_basic_info_fact.sql` 将 `political` 类别的记录迁入 `basic`，事实键保持 `political_status`，并按 `basic` 重算受影响版本的 `value_hash`。引用这些事实的待审计划会显示依据变化。

`0024_remove_custom_language_fact.sql` 将非固定键的语言测试实例置为 `revoked`，并增加 `ck_fact_language_key` 约束，阻止新的非固定键语言测试变为有效实例。历史版本保留。

`0025_academic_fact_fields.sql` 按用户将同时有效且已确认的 `makeup_courses`、`repeat_courses` 相加，写入 `makeup_or_repeat_courses` 的首个确认版本。只有一项有效时，合计留空。旧实例停用，原有版本保留；两个旧键禁止重新录入。与新学分键同名的历史自定义事实保留为停用记录；该迁移不推断学分完成情况。

`0033_recommendation_letter_fact.sql` 增加 `recommendation` 类别、`core.fact_document` 表与 `core.fact_version.document_id` 引用。该迁移不转换既有事实。

### 15.2 行级安全

`core.fact` 要求所有者等于当前工作区所有者：

```sql
CREATE POLICY fact_by_owner ON core.fact
    USING (owner_id = (
        SELECT w.owner_id FROM core.workspace w
        WHERE w.id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid));
```

`core.fact_version` 要求所属事实对当前工作区可见：

```sql
CREATE POLICY fact_version_by_owner ON core.fact_version
    USING (EXISTS (
        SELECT 1 FROM core.fact f WHERE f.fact_id = fact_version.fact_id));
```

`core.fact_document` 要求所有者等于当前工作区所有者：

```sql
CREATE POLICY fact_document_by_owner ON core.fact_document
    USING (owner_id = (
        SELECT w.owner_id FROM core.workspace w
        WHERE w.id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid));
```

### 15.3 事实键约束

`language`、`certificate`、`competition`、`experience` 与 `recommendation` 的固定键由后端校验，其中 `recommendation` 只接受 `letters`；`other` 的键按 `^[a-z][a-z0-9_.]{0,63}$` 校验，且不得与注册键重名。数据库对有效语言测试实例执行固定键约束。

## 16. 验收场景

| 编号 | 场景 | 预期 |
| :--- | :--- | :--- |
| F-01 | 首次保存名次 | 返回版本 1，`created` 为 `true`，`value_text` 为 `5/120` |
| F-02 | 首次保存百分位 | 返回版本 1，`value_text` 为 `前 4.2%` |
| F-03 | 保存相同值、范围和生效日 | 不新增版本，`created` 为 `false` |
| F-04 | 保存新值 | 实例内版本号递增，旧版本转为 `superseded` |
| F-05 | 单值类别重复新建 | 返回 `409 fact_key_occupied` |
| F-06 | 多实例类别新建同键第二条 | 成功，返回新的 `fact_id` |
| F-07 | 读取当前事实 | 只返回当前用户的有效确认版本 |
| F-08 | 读取版本历史 | 按 `version_no` 倒序返回当前与历史版本 |
| F-09 | 更新类别或事实键 | 返回 `422 fact_identity_mismatch` |
| F-10 | 更新已停用实例 | 返回 `409 fact_revoked` |
| F-11 | 停用事实 | 实例不再出现在事实列表，返回 `revoked_at` |
| F-12 | 事实变化后读取计划 | `basis_status` 为 `stale`，`stale_facts` 描述变化 |
| F-13 | 事实变化后确认计划 | 计划转为 `expired`，返回 `409 basis_changed` |
| F-14 | A 用户保存事实后读取 B 用户 | B 用户不可见，访问单条返回 `404 fact_not_found` |
| F-15 | A 用户保存事实后读取本人另一事项 | 事实可用，依据状态按该事项的相关键计算 |
| F-16 | Agent 运行的 `confirmed_facts` 含注册键 | 返回 `422 managed_fact_key`，不创建运行 |
| F-17 | 运行期间事实版本变化 | 运行失败为 `409 version_conflict`，不写入旧依据候选 |
| F-18 | 运行期间另一用户的事实变化 | 当前运行不受影响 |
| F-19 | 保存 GPA | 版本 1，`value` 包含 `value` 与 `scale` |
| F-20 | 保存语言测试 | 四个固定键按规则生成展示文本 |
| F-21 | GPA 超过 4.0 | 返回 `422 invalid_fact_value`，定位 `value.value` |
| F-22 | 语言分数超出范围 | 返回 `422 invalid_fact_value`，定位 `value.score` 或 `value.overall` |
| F-23 | 保存证书与竞赛 | 标题必填，等级参与名称与等级匹配 |
| F-24 | 保存经历 | 进行中经历缺结束日期可保存，结束时缺结束日期拒绝 |
| F-25 | 经历条件自查 | 缺少该类型的经历时待补充；有该类型记录时按 `kind` 汇总段数、月数与时数，未填时数且时数不足时待用户核对 |
| F-26 | 迁移旧数据 | 学业表现按用户合并，语言、证书与竞赛按原事项拆分 |
| F-27 | 保存政治面貌 | 类别为 `basic`，`value` 为 `{"code": "01"}`，`value_text` 为 `中共党员` |
| F-28 | 政治面貌取 13 类之外的代码 | 返回 `422 invalid_fact_value`，`details.issues` 含 `invalid_political_status` |
| F-29 | 重复新建政治面貌 | 返回 `409 fact_key_occupied` |
| F-30 | 保存姓名、院校与专业 | 去除首尾空白，`value` 为 `{"value": "…"}`，`value_text` 与取值一致 |
| F-31 | 保存性别 | `{"code": "male"}` 的 `value_text` 与 Agent 取值为 `男` |
| F-32 | 保存出生日期 | `{"date": "2000-01-02"}`，`value_text` 为同一日期；格式错误、年份越界或晚于当天返回 `422 invalid_fact_value` |
| F-33 | 保存入学与毕业年份 | `value_text` 为 `2022 年`、`2026 年`；非四位或越界返回 `422 invalid_fact_value` |
| F-34 | 同一 basic 事实键重复新建 | 返回 `409 fact_key_occupied` |
| F-35 | 迁移政治面貌 | 原 `political` 记录改为 `basic`，`political_status` 键不变，版本指纹按 `basic` 重算 |
| F-36 | 保存非固定键语言测试 | 返回 `422 unsupported_fact_key`，不创建实例 |
| F-37 | 迁移非固定键语言测试 | 实例转为 `revoked`，历史版本保留，不再出现在当前列表 |
| F-38 | 上传 PDF、DOCX 与图片 | 返回 `201`，`content_type` 按文件内容识别 |
| F-39 | 上传不支持的格式、空文件或超过 20 MB | 分别返回 `422 unsupported_fact_document_format`、`422 invalid_fact_document`、`413 fact_document_too_large` |
| F-40 | 推荐信缺少推荐人或电子文档 | 返回 `422 invalid_fact_value`，`details.issues` 定位缺失字段 |
| F-41 | 推荐信引用其他用户的电子文档 | 返回 `422 invalid_fact_value`，`issues` 含 `document_not_found` |
| F-42 | 更新推荐信并更换电子文档 | 生成新版本，旧文档仍可读取；删除旧文档返回 `409 fact_document_in_use` |
| F-43 | 删除未被引用的电子文档 | 返回 `204`，再次读取返回 `404 fact_document_not_found` |
| F-44 | 两份不同推荐人的合规推荐信 | `letters` 规则返回 `matched` |
| F-45 | 推荐信缺少资格记录 | `letters` 规则返回 `needs_user_review`，`missing_fields` 为空 |
| F-46 | 规则要求职称且推荐信未填写职称 | `letters` 规则返回 `needs_user_review` |
