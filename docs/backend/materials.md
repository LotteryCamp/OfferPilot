# 事项材料接口

| 项目 | 内容 |
| :--- | :--- |
| 接口前缀 | `/api/v1` |
| 数据格式 | JSON，UTF-8；导出为 DOCX |
| 适用范围 | 多用户后端 |
| 业务契约 | [`api.md`](api.md)、[`core-flow-contract.md`](../development/core-flow-contract.md) |
| 数据库迁移 | `0026_material_workspace.sql` |
| 需求依据 | HHY-F07、HHY-F08、HHY-F10、HHY-UC05；AC08、AC09、AC24、AC27、AC28 |

## 1. 范围与约束

本接口覆盖当前工作区中的事项材料：材料的创建与读取、模型草拟与手工版本、区块编辑、逐块接受或拒绝、定稿，以及 DOCX 导出。事项材料是用户在具体事项内撰写并导出的文件；个人材料库中的证明文件由个人资料接口管理，不在本接口内。

- 所有接口要求有效登录会话，写请求校验 `Origin`。身份、Cookie 与 CSRF 规则见 [`api.md`](api.md) 第 2.2 节。
- 请求字段执行严格校验，未声明字段返回 `422 validation_error`；字符串字段在写入前去除首尾空白。
- 材料、版本与导出件均按事项所属工作区隔离；跨账号读取统一返回 `404`。
- 版本号只增。`draft` 版本允许更新生效文本与逐块决定；`final` 版本冻结；`frozen` 由事项归档设置，本接口不提供该操作。
- 模型草拟只在有效模型事实访问授权下发起；没有授权时不调用模型，返回 `422 fact_access_required`。手工版本不调用模型。
- DOCX 导出不改变材料状态，也不改变事项的外部提交状态。

## 2. 资源与状态

### 2.1 资源路径

| 方法 | 路径 | 用途 |
| :--- | :--- | :--- |
| `GET` | `/api/v1/matters/{matter_id}/materials` | 读取事项材料列表 |
| `POST` | `/api/v1/matters/{matter_id}/materials` | 在事项中创建材料 |
| `GET` | `/api/v1/materials/{material_id}` | 读取材料、当前版本与版本历史 |
| `POST` | `/api/v1/materials/{material_id}/versions` | 通过模型生成草稿版本或修订版本 |
| `POST` | `/api/v1/materials/{material_id}/versions/manual` | 不调用模型，创建手工版本 |
| `GET` | `/api/v1/material-versions/{version_id}` | 读取版本详情与区块 |
| `PATCH` | `/api/v1/material-versions/{version_id}/blocks/{block_id}` | 编辑区块文本，或接受、拒绝、撤销建议 |
| `POST` | `/api/v1/material-versions/{version_id}/finalize` | 定稿 |
| `POST` | `/api/v1/material-versions/{version_id}/exports` | 生成 DOCX 导出件 |
| `GET` | `/api/v1/material-exports/{export_id}` | 下载导出件 |
| `POST` | `/api/v1/materials/{material_id}/operations/{operation_id}/cancel` | 取消进行中的模型草拟 |

### 2.2 版本状态

| 状态 | 含义 | 允许的操作 |
| :--- | :--- | :--- |
| `draft` | 草稿版本，文本与建议可以调整 | 编辑区块、接受或拒绝、定稿、导出未定稿副本 |
| `final` | 已定稿版本 | 读取、导出；再次改稿需创建新版本 |
| `frozen` | 事项归档后冻结的版本 | 读取、导出 |

### 2.3 区块决定

| 决定 | 含义 | 生效文本 |
| :--- | :--- | :--- |
| `pending` | 建议尚未处理 | `suggestion.base_text` |
| `accepted` | 已接受建议 | `suggestion.candidate_text` |
| `rejected` | 已拒绝建议 | `suggestion.base_text` |
| `edited` | 用户直接编辑 | 用户提交的文本 |

没有建议的区块不产生决定，`decision` 为 `null`。

### 2.4 派生状态

| 字段 | 含义 |
| :--- | :--- |
| `missing_fact_keys` | 本次草拟未取得、影响材料完整性的已登记事实键。来源为模型输出，服务端校验后保存。 |
| `stale_facts` | 版本记录的事实版本与本人当前有效事实不一致的条目。读取、定稿与导出时实时计算。 |
| `is_current` | 该版本是否为材料当前指向的最新版本。 |

## 3. 对象

### 3.1 材料

```json
{
  "material_id": "c0000000-0000-4000-8000-000000000001",
  "matter_id": "a0000000-0000-4000-8000-000000000001",
  "material_type": "个人陈述",
  "requirement": {
    "requirement_id": "b0000000-0000-4000-8000-000000000001",
    "label": "个人陈述",
    "obligation_nature": "required"
  },
  "current_version": {
    "version_id": "c0000000-0000-4000-8000-000000000002",
    "version_no": 2,
    "status": "draft",
    "created_at": "2026-09-09T01:00:00+00:00"
  },
  "latest_final_version": null,
  "versions": [],
  "created_at": "2026-09-09T01:00:00+00:00"
}
```

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `material_id` | UUID | 材料标识 |
| `matter_id` | UUID | 所属事项 |
| `material_type` | string | 材料类型，去除首尾空白后 1—48 字符 |
| `requirement` | object \| null | 关联要求摘要；未关联时为 `null` |
| `requirement.requirement_id` | UUID | 要求标识 |
| `requirement.label` | string | 要求标题 |
| `requirement.obligation_nature` | string | `required`、`advised`、`optional` 或 `to_verify` |
| `current_version` | object \| null | 当前版本摘要；材料尚无版本时为 `null` |
| `latest_final_version` | object \| null | 最近一个 `final` 版本摘要 |
| `versions` | array | 版本摘要列表，按 `version_no` 倒序；仅在材料详情中返回 |
| `created_at` | timestamptz | 创建时间 |

版本摘要：

```json
{
  "version_id": "c0000000-0000-4000-8000-000000000002",
  "version_no": 2,
  "status": "draft",
  "is_current": true,
  "block_count": 3,
  "pending_block_count": 1,
  "missing_fact_keys": [],
  "stale_facts": [],
  "created_at": "2026-09-09T01:00:00+00:00",
  "finalized_at": null
}
```

### 3.2 版本详情

```json
{
  "version_id": "c0000000-0000-4000-8000-000000000002",
  "material_id": "c0000000-0000-4000-8000-000000000001",
  "version_no": 2,
  "status": "draft",
  "is_current": true,
  "base_version_id": "c0000000-0000-4000-8000-000000000001",
  "fact_access_mode": "standing",
  "fact_refs": [],
  "blocks": [
    {
      "block_id": "d0000000-0000-4000-8000-000000000001",
      "title": "个人陈述",
      "text": "现有文本",
      "decision": "pending",
      "decided_at": null,
      "fact_refs": [],
      "suggestion": {
        "base_text": "现有文本",
        "candidate_text": "候选文本",
        "reason": "补充科研经历与排名依据",
        "fact_refs": [
          {
            "fact_id": "d0000000-0000-4000-8000-000000000001",
            "fact_key": "experience.research",
            "version_no": 1,
            "value_hash": "b1e4c7d9a0f2c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3"
          }
        ]
      }
    }
  ],
  "missing_fact_keys": [],
  "stale_facts": [],
  "authors": null,
  "contributors": null,
  "contribution_confirmed": false,
  "created_at": "2026-09-09T01:00:00+00:00",
  "finalized_at": null
}
```

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `version_id` | UUID | 版本标识 |
| `version_no` | integer | 材料内递增版本号，从 1 开始 |
| `status` | string | `draft`、`final` 或 `frozen` |
| `is_current` | boolean | 是否为材料当前版本 |
| `base_version_id` | UUID \| null | 修订所基于的版本；新草稿或手工版本为 `null` |
| `fact_access_mode` | string | `standing`、`temporary` 或 `none`；手工版本为 `none` |
| `fact_refs` | array | 版本依据的事实版本引用；格式与 `suggestion.fact_refs` 相同 |
| `blocks` | array | 按材料顺序排列的区块 |
| `missing_fact_keys` | string[] | 待补充的已登记事实键 |
| `stale_facts` | array | 事实版本变化条目 |
| `authors` | string \| null | 作者文本记录 |
| `contributors` | string \| null | 贡献者文本记录 |
| `contribution_confirmed` | boolean | 贡献是否已确认 |
| `finalized_at` | timestamptz \| null | 定稿时间 |

### 3.3 区块

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `block_id` | UUID | 区块标识，由服务端分配 |
| `title` | string \| null | 区块标题，最长 120 字符 |
| `text` | string | 当前生效文本，最长 20000 字符 |
| `decision` | string \| null | `pending`、`accepted`、`rejected` 或 `edited`；无建议时为 `null` |
| `decided_at` | timestamptz \| null | 最近一次决定时间 |
| `fact_refs` | array | 支撑该区块的事实版本引用；有建议时取建议的引用，新草稿取生成时的引用 |
| `suggestion` | object \| null | 草拟建议；无建议时为 `null` |
| `suggestion.base_text` | string | 建议生成前的文本 |
| `suggestion.candidate_text` | string | 候选文本 |
| `suggestion.reason` | string | 修改理由，1—500 字符 |
| `suggestion.fact_refs` | array | 候选文本引用的事实版本 |

`text` 与 `suggestion` 的关系：

- `decision = pending` 时，`text` 等于 `base_text`。
- `decision = accepted` 时，`text` 等于 `candidate_text`。
- `decision = rejected` 或 `pending` 时，`text` 等于 `base_text`。
- `decision = edited` 时，`text` 为用户提交的文本。

事实引用条目：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `fact_id` | UUID | 事实实例 |
| `fact_key` | string | 事实键 |
| `version_no` | integer | 引用的事实版本 |
| `value_hash` | string | 该版本的值哈希 |

### 3.4 导出件

```json
{
  "export_id": "e0000000-0000-4000-8000-000000000001",
  "version_id": "c0000000-0000-4000-8000-000000000002",
  "material_id": "c0000000-0000-4000-8000-000000000001",
  "version_no": 2,
  "is_draft": true,
  "filename": "个人陈述-v2-未定稿.docx",
  "content_hash": "b1e4c7d9a0f2c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3",
  "byte_size": 18342,
  "created_at": "2026-09-09T01:00:00+00:00",
  "download_path": "/api/v1/material-exports/e0000000-0000-4000-8000-000000000001"
}
```

## 4. 接口

### 4.1 创建材料

`POST /api/v1/matters/{matter_id}/materials`

请求字段：

| 字段 | 类型 | 必填 | 约束 |
| :--- | :--- | :--- | :--- |
| `material_type` | string | 是 | 去除首尾空白后 1—48 字符，不允许换行 |
| `requirement_id` | UUID | 否 | 关联要求必须属于当前事项 |

`material_type` 须为事项所引用模板版本 `material_types` 中声明的名称；模板未声明任何材料类型时不受此约束。声明项可以是字符串，也可以是含 `name` 字段的对象。未命中声明时返回 `422 material_type_not_declared`，`details.declared_types` 列出可选名称。

同一事项中，`material_type` 与 `requirement_id` 均相同的材料只能存在一条；重复创建返回 `409 material_exists`。

响应 `201`：

```json
{
  "material": {
    "material_id": "c0000000-0000-4000-8000-000000000001",
    "matter_id": "a0000000-0000-4000-8000-000000000001",
    "material_type": "个人陈述",
    "requirement": null,
    "current_version": null,
    "latest_final_version": null,
    "versions": [],
    "created_at": "2026-09-09T01:00:00+00:00"
  }
}
```

### 4.2 读取材料列表

`GET /api/v1/matters/{matter_id}/materials`

响应 `200`：

```json
{
  "materials": []
}
```

数组元素为材料对象，按 `created_at` 升序。

### 4.3 读取材料详情

`GET /api/v1/materials/{material_id}`

响应 `200`：

```json
{
  "material": {}
}
```

材料对象包含 `versions`，按 `version_no` 倒序；每个版本包含摘要字段，不包含区块内容。

### 4.4 生成草稿或修订版本

`POST /api/v1/materials/{material_id}/versions`

请求头：

| 字段 | 值 |
| :--- | :--- |
| `Idempotency-Key` | UUID 字符串，必填 |

请求字段：

| 字段 | 类型 | 必填 | 约束 |
| :--- | :--- | :--- | :--- |
| `base_version_id` | UUID | 否 | 修订基线版本，必须属于当前材料；省略时生成新草稿 |
| `block_ids` | UUID[] | 否 | 仅修订指定区块；必须与 `base_version_id` 同时出现；省略时修订基线的全部区块 |
| `instruction` | string | 否 | 草拟或改写指令，1—500 字符 |
| `fact_ids` | UUID[] | 是 | 本次草拟选用的事实，1—50 个；必须是本人当前有效且已确认的事实 |
| `fact_access_grant_id` | UUID | 否 | 常驻授权关闭时的临时同意；常驻授权开启时忽略 |
| `expected_fact_access_mode` | string | 否 | `none`、`standing` 或 `temporary`；与实际模式不符返回 `409 fact_access_mode_changed` |

服务端行为：

```mermaid
sequenceDiagram
    participant C as 前端
    participant API as 业务 API
    participant FA as 事实访问授权
    participant M as 模型服务
    participant DB as PostgreSQL

    C->>API: POST /materials/{id}/versions
    API->>FA: 校验并消费常驻授权或临时同意
    FA-->>API: 授权通过
    API->>M: 草拟请求（公开信息、所选事实、基线文本）
    M-->>API: 区块与待补事实
    API->>API: 校验输出与基线摘要
    API->>DB: 写入新版本并更新当前版本
    API-->>C: 201 版本详情
```

1. 校验材料归属、基线版本归属与 `block_ids` 属于基线版本，并记录基线版本的文本与决定摘要。
2. 解析事实访问模式；没有常驻授权且没有临时同意时返回 `422 fact_access_required`，不调用模型。
3. 校验 `fact_ids` 全部为本人 `active` 且 `confirmed` 的事实；临时同意的 `fact_scope` 必须覆盖全部所选事实。
4. 在事实访问授权与工作区依据的共享锁内复查授权仍然有效、所选事实版本未变化，然后调用模型。只发送公开事项信息、所选事实值、基线区块文本与用户指令；模型调用期间不持有材料行锁。授权已撤回返回 `422 fact_access_required`，事实版本已变化返回 `409 material_basis_changed`，两种情况均不发起模型调用。
5. 校验模型输出后，在短事务内锁定材料行与操作行，复查基线版本摘要未变化，取 `version_no = max(version_no) + 1`，写入新版本，状态为 `draft`，并把材料的 `current_version_id` 指向该版本。
6. 基线版本在模型调用期间被编辑或重新定稿时返回 `409 material_version_conflict`，不写入版本。
7. 模型调用期间收到取消请求时，在写入前返回 `409 operation_cancelled`，不写入版本；`details.material` 返回材料当前状态，已有版本与已接受文本保持不变。

响应 `201`：

```json
{
  "version": {},
  "fact_access_mode": "standing",
  "replayed": false
}
```

`version` 为版本详情。相同 `Idempotency-Key` 重放返回同一版本，`replayed` 为 `true`；同一键用于其他材料或其他操作返回 `409 operation_conflict`。模型调用失败或草拟被取消时不创建版本，失败请求不占用该幂等键。

新版本的区块规则：

- 新草稿由模型给出区块顺序与文本，服务端为每个区块分配 `block_id`。
- 修订版本沿用基线区块的 `block_id` 与标题；模型返回的 `title` 不生效，区块决定只作用于正文。
- 修订版本必须为每个选中的区块返回一条结果；缺少、重复或新增区块均视为无效输出。
- 候选文本与基线文本相同的区块不产生建议，`suggestion` 为 `null`。

### 4.5 创建手工版本

`POST /api/v1/materials/{material_id}/versions/manual`

请求头：

| 字段 | 值 |
| :--- | :--- |
| `Idempotency-Key` | UUID 字符串，必填 |

请求字段：

| 字段 | 类型 | 必填 | 约束 |
| :--- | :--- | :--- | :--- |
| `blocks` | array | 是 | 1—100 个区块；至少一个区块文本非空 |
| `blocks[].title` | string | 否 | 最长 120 字符 |
| `blocks[].text` | string | 是 | 最长 20000 字符 |

手工版本不调用模型，不要求事实访问授权，`fact_access_mode` 为 `none`。版本状态为 `draft`，区块没有建议，`decision` 为 `null`。服务端为每个区块分配 `block_id` 并更新材料的 `current_version_id`。

响应 `201`：

```json
{
  "version": {},
  "replayed": false
}
```

相同 `Idempotency-Key` 重放返回同一版本；同一键用于其他材料返回 `409 operation_conflict`。

### 4.6 读取版本

`GET /api/v1/material-versions/{version_id}`

响应 `200`：

```json
{
  "version": {}
}
```

响应包含版本详情与实时计算的 `stale_facts`。

### 4.7 编辑区块或逐块决定

`PATCH /api/v1/material-versions/{version_id}/blocks/{block_id}`

请求体提交 `text` 或 `decision` 中的一个，不能同时提交：

```json
{
  "text": "用户修改后的文本"
}
```

```json
{
  "decision": "accepted"
}
```

| 字段 | 类型 | 约束 |
| :--- | :--- | :--- |
| `text` | string | 0—20000 字符 |
| `decision` | string | `accepted`、`rejected` 或 `pending` |

行为：

| 请求 | 结果 |
| :--- | :--- |
| `text` | 写入生效文本，`decision = edited`，`decided_at` 为当前时间 |
| `decision = accepted` | 生效文本改为 `candidate_text`，`decision = accepted` |
| `decision = rejected` | 生效文本改为 `base_text`，`decision = rejected` |
| `decision = pending` | 生效文本改为 `base_text`，`decision = pending`，`decided_at = null` |

- 仅 `draft` 版本允许修改；其他状态返回 `409 material_version_not_draft`。
- 区块必须带有建议才能接受、拒绝或撤销；否则返回 `422 material_block_has_no_suggestion`。
- 重复提交同一决定返回 `200` 与相同状态。

响应 `200`：

```json
{
  "block": {},
  "version": {
    "version_id": "c0000000-0000-4000-8000-000000000002",
    "version_no": 2,
    "status": "draft",
    "is_current": true,
    "block_count": 3,
    "pending_block_count": 0,
    "missing_fact_keys": [],
    "stale_facts": [],
    "created_at": "2026-09-09T01:00:00+00:00",
    "finalized_at": null
  }
}
```

### 4.8 定稿

`POST /api/v1/material-versions/{version_id}/finalize`

请求头：

| 字段 | 值 |
| :--- | :--- |
| `Idempotency-Key` | UUID 字符串，必填 |

请求字段：

| 字段 | 类型 | 必填 | 约束 |
| :--- | :--- | :--- | :--- |
| `authors` | string | 否 | 最长 200 字符；省略时使用当前账户显示名 |
| `contributors` | string | 否 | 最长 500 字符 |
| `contribution_confirmed` | boolean | 是 | 必须为 `true` |

定稿条件：

1. 版本状态为 `draft`；`final` 或 `frozen` 返回 `409 material_version_not_draft`。
2. 所有带建议的区块均已完成接受、拒绝或编辑；仍有 `pending` 时返回 `409 material_pending_blocks`，`details.block_ids` 列出未处理区块。
3. `missing_fact_keys` 为空；否则返回 `409 material_missing_facts`，`details.fact_keys` 列出待补事实。
4. `stale_facts` 为空；否则返回 `409 material_basis_changed`，`details.stale_facts` 列出变化条目。
5. `contribution_confirmed` 为 `true`；否则返回 `409 contribution_unconfirmed`。

通过后写入 `status = final`、`authors`、`contributors`、`contribution_confirmed` 与 `finalized_at`。材料的 `current_version_id` 保持不变。

响应 `200`：

```json
{
  "version": {},
  "replayed": false
}
```

同一 `Idempotency-Key` 重放返回原结果；版本已由其他操作定稿时，使用相同键返回原结果，使用不同键返回 `409 material_version_not_draft`。

### 4.9 导出 DOCX

`POST /api/v1/material-versions/{version_id}/exports`

请求头：

| 字段 | 值 |
| :--- | :--- |
| `Idempotency-Key` | UUID 字符串，必填 |

请求体为空。任何状态的版本均可导出。

行为：

1. 在事务内读取版本当前生效文本、`status`、`missing_fact_keys` 与实时 `stale_facts`。
2. 生成 DOCX：标题为材料类型，版本行包含 `v{version_no}` 与状态；按区块顺序写入标题与文本。
3. `status != final` 时，文件名追加 `-未定稿`，文档首页加入“未定稿”标识。
4. `missing_fact_keys` 非空时，文档末尾加入待补清单；`stale_facts` 非空时加入“依据事实已变化”提示。
5. 导出件写入服务端私有文件存储，`material_export.object_key` 只保存存储键，不返回公开 URL。

响应 `201`：

```json
{
  "export": {},
  "replayed": false
}
```

同一 `Idempotency-Key` 重放返回同一导出件；同一键用于其他版本返回 `409 operation_conflict`。导出失败时不写入记录，返回 `500 material_export_failed`。

### 4.10 下载导出件

`GET /api/v1/material-exports/{export_id}`

响应 `200`，响应体为 DOCX 字节：

| 响应头 | 值 |
| :--- | :--- |
| `Content-Type` | `application/vnd.openxmlformats-officedocument.wordprocessingml.document` |
| `Content-Disposition` | `attachment; filename*=UTF-8''<encoded-filename>` |
| `Content-Length` | 文件字节数 |
| `ETag` | `export.content_hash` |
| `Cache-Control` | `private, no-store` |

导出件只允许所有者下载；其他账户返回 `404 material_export_not_found`。

### 4.11 取消模型草拟

`POST /api/v1/materials/{material_id}/operations/{operation_id}/cancel`

`operation_id` 为发起草拟时使用的 `Idempotency-Key`。请求体为空，不要求 `Idempotency-Key`。

行为：

1. 操作必须属于当前用户与材料；否则返回 `404 material_operation_not_found`。
2. 操作为 `running` 时写为 `cancel_requested`；草拟在模型返回后、写入版本前读取该状态，放弃写入并返回 `409 operation_cancelled`。
3. 操作已在取消中时返回相同结果；操作已完成或失败时返回实际状态，`cancelled` 为 `false`。
4. 取消不修改任何材料版本；已存在的版本、区块文本与决定保持不变。

响应 `200`：

```json
{
  "cancelled": true,
  "material": {}
}
```

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `cancelled` | boolean | 本次请求是否使操作进入或保持取消状态；操作已完成或失败时为 `false` |
| `material` | object | 材料当前状态，不含 `versions`；作为继续编辑或重新草拟的入口 |

## 5. 草拟授权与出站

### 5.1 授权模式

| 模式 | 条件 | 出站事实 |
| :--- | :--- | :--- |
| `standing` | 用户开启常驻授权 | 请求 `fact_ids` 选中的事实值 |
| `temporary` | 常驻授权关闭，用户为本次草拟申请临时同意 | 临时同意 `fact_scope.fact_ids` 覆盖的选中事实值 |
| `none` | 仅手工版本 | 不调用模型，无出站 |

临时同意通过 `POST /api/v1/model-fact-access-grants` 申请，字段为 `operation_type = material_draft`、`operation_ref = matter_id`、`fact_ids = 本次选中的事实`。草拟开始时，服务端在事务内核对所有者、状态、有效期、授权版本、操作类型与事项，通过后将状态写为 `used`，并把 `bound_operation_id` 记录为本次请求的 `Idempotency-Key`。草拟未产生版本时，服务端将该同意置为失效并解除与幂等键的绑定，再次草拟需要重新申请；产生的版本保留该同意记录。

### 5.2 出站内容

模型请求只包含：

- 事项目标、适用年度与公开范围属性。
- 材料类型与关联要求的标题、义务性质、要求文本及公开来源定位。
- 用户选中的事实值及其 `fact_id`、`fact_key`、`version_no`、`value_hash`。
- 修订时的基线区块标题与文本。
- 用户指令。

日志、错误响应与审计记录不保存材料正文、事实值或模型请求正文。

### 5.3 模型输出与校验

模型输出结构：

```json
{
  "blocks": [
    {
      "block_id": "d0000000-0000-4000-8000-000000000001",
      "title": "个人陈述",
      "candidate_text": "候选文本",
      "reason": "补充科研经历与排名依据",
      "fact_refs": ["d0000000-0000-4000-8000-000000000001"]
    }
  ],
  "missing_fact_keys": []
}
```

服务端校验：

- 区块数量 1—100。新草稿可以省略 `block_id`，由服务端分配；修订必须提供 `block_id` 且与基线区块一致。
- 修订必须覆盖全部 `block_ids`，不得新增或重复区块。
- `candidate_text` 最长 20000 字符，`title` 最长 120 字符。
- `reason` 在有建议时必填，1—500 字符。
- `fact_refs` 只能引用本次 `fact_ids` 中的事实；每项必须解析为当前所选版本。
- `missing_fact_keys` 只能包含已登记事实键或符合事实键格式的自定义键。
- 校验失败时不写入版本，返回 `502 material_draft_failed`，`details.code = validation_failed`。

模型不可用、超时或输出结构无效时统一返回 `502 material_draft_failed`：

| `details.code` | 含义 | `details.retryable` |
| :--- | :--- | :--- |
| `model_not_configured` | 模型服务未配置 | `false` |
| `model_error` | 上游服务异常 | `true` |
| `timeout` | 超过配置的模型超时 | `true` |
| `validation_failed` | 输出结构、事实引用或区块校验失败 | `true` |

## 6. 并发、幂等与一致性

- 模型调用期间不持有材料行锁。调用完成后在短事务内锁定材料行与操作行，复查基线摘要并写入新版本；`version_no` 由数据库唯一约束兜底。
- `PATCH` 区块锁定版本行；版本状态在锁内复查。
- 同一材料同时发起多个草拟请求时，按各自模型调用完成顺序依次写入；后完成的请求取得更大的 `version_no` 并成为当前版本。
- 同一 `Idempotency-Key` 的并发请求由后端按用户与幂等键串行处理：草拟、手工版本、定稿与导出都先取得同一数据库会话级咨询锁，再查询该键已产生的记录，跨进程生效。后到的请求等待首个请求结束后返回其原结果；同一键用于不同材料、版本或操作返回 `409 operation_conflict`。模型调用失败或取消后该键可再次使用。
- 取消请求不等待模型调用，直接写入操作状态；草拟在写入版本前读取该状态，两者以操作行锁串行。
- 手工创建与定稿在短事务内锁定材料或版本行。
- `Idempotency-Key` 在生成、手工版本、定稿与导出接口上必填。重放返回首次成功结果；同一键用于不同材料、版本或操作返回 `409 operation_conflict`。
- 定稿与导出在事务内读取版本快照；导出记录只增不改。
- `stale_facts` 在读取版本、定稿和导出时计算：版本事实引用的 `fact_id` 已停用、缺失，或当前确认版本的 `version_no` / `value_hash` 与引用不同即视为变化。

## 7. 错误码

| HTTP 状态 | `code` | 含义 |
| :--- | :--- | :--- |
| 400 | `invalid_idempotency_key` | `Idempotency-Key` 不是 UUID |
| 401 | `authentication_required` | 缺少有效会话 |
| 403 | `csrf_origin_rejected` | 写请求来源校验失败 |
| 404 | `matter_not_found` | 事项不存在或不属于当前工作区 |
| 404 | `material_not_found` | 材料不存在或不属于当前工作区 |
| 404 | `material_version_not_found` | 版本不存在或不属于当前材料 |
| 404 | `material_block_not_found` | 区块不存在 |
| 404 | `material_export_not_found` | 导出件不存在或不属于当前用户 |
| 404 | `material_operation_not_found` | 取消的草拟操作不存在或不属于材料 |
| 409 | `material_exists` | 同一事项、材料类型与要求已有材料 |
| 409 | `operation_cancelled` | 草拟已被取消，未写入版本；`details.material` |
| 409 | `material_version_not_draft` | 版本不是草稿，不能编辑或定稿 |
| 409 | `material_version_conflict` | 模型调用期间基线版本已被修改；`details.base_version_id` |
| 409 | `material_pending_blocks` | 定稿时仍有未决定建议；`details.block_ids` |
| 409 | `material_missing_facts` | 定稿时仍有待补事实；`details.fact_keys` |
| 409 | `material_basis_changed` | 版本引用或本次草拟所选的事实版本已变化；`details.stale_facts` |
| 409 | `contribution_unconfirmed` | 未确认贡献 |
| 409 | `fact_access_mode_changed` | 实际授权模式与 `expected_fact_access_mode` 不符 |
| 409 | `operation_conflict` | 幂等键已用于其他材料、版本或操作 |
| 422 | `validation_error` | 请求字段校验失败 |
| 422 | `unknown_requirement` | 关联要求不属于当前事项 |
| 422 | `material_type_not_declared` | 材料类型未在事项模板中声明；`details.declared_types` |
| 422 | `fact_access_required` | 没有常驻授权或临时同意，或授权在出站前被撤回；未发起草拟 |
| 422 | `fact_access_grant_invalid` | 临时同意无效、过期、已使用或未覆盖所选事实 |
| 422 | `fact_selection_invalid` | 所选事实不存在、已停用或未确认；`details.fact_ids` |
| 422 | `material_block_has_no_suggestion` | 区块没有可接受、拒绝或撤销的建议 |
| 502 | `material_draft_failed` | 模型草拟失败；`details.code` 与 `details.retryable` |
| 500 | `material_export_failed` | DOCX 生成或存储失败；`details.retryable = true` |
| 500 | `internal_error` | 未预期的服务错误 |

## 8. 数据库前提

迁移 `0026_material_workspace.sql` 新增以下结构，并启用行级安全策略：

| 表 | 关键列 | 约束与索引 |
| :--- | :--- | :--- |
| `core.material` | `id`、`matter_id`、`requirement_id`、`material_type`、`current_version_id`、`created_at` | `UNIQUE NULLS NOT DISTINCT (matter_id, material_type, requirement_id)`；`ix_material_matter`；随事项级联删除，关联要求删除时置空 |
| `core.material_version` | `id`、`material_id`、`version_no`、`content jsonb`、`diff jsonb`、`accepted_patches jsonb`、`missing_fact_keys text[]`、`basis jsonb`、`authors`、`contributors`、`contribution_confirmed`、`status`、`operation_id`、`finalize_operation_id`、`created_at`、`finalized_at` | `UNIQUE (material_id, version_no)`；`UNIQUE (material_id, operation_id)`；`UNIQUE (material_id, finalize_operation_id)`；`CHECK (status IN ('draft','final','frozen'))`；`CHECK (status <> 'final' OR contribution_confirmed)` |
| `core.material_export` | `id`、`version_id`、`workspace_id`、`owner_id`、`object_key`、`content_hash`、`byte_size`、`filename`、`is_draft`、`operation_id`、`created_at` | `UNIQUE (version_id, operation_id)`；按工作区与所有者过滤 |
| `core.material_operation` | `operation_id`、`workspace_id`、`owner_id`、`material_id`、`status`、`created_at`、`updated_at` | 主键 `(owner_id, operation_id)`；`CHECK (status IN ('running','cancel_requested','completed','failed'))`；随材料级联删除 |

`content` 保存 `{"blocks": [{"block_id","title","text"}]}`；`diff` 保存建议的 `base_text`、`candidate_text`、`reason` 与 `fact_refs`；`accepted_patches` 保存区块决定与时间；`basis` 保存 `base_version_id`、`fact_access_mode`、版本级 `fact_refs` 与区块级 `block_fact_refs`。`material.current_version_id` 的外键在两张表创建后补充。DOCX 对象键由 `material_export` 保存，`material_version` 不保存二进制或对象键。

`core.material` 与 `core.material_version` 按事项所属工作区启用行级安全策略；`core.material_export` 按 `workspace_id` 与 `owner_id` 过滤。导出件字节写入服务端私有文件存储，数据库只保存对象键与摘要。

## 9. 验收映射

| 条目 | 验证方式 |
| :--- | :--- |
| HHY-F07 材料与要求映射 | 创建材料时绑定要求；列表与详情返回要求摘要 |
| HHY-F08 局部起草、接受差异并导出 | 生成或修订版本；逐块接受、拒绝、编辑；导出 DOCX |
| HHY-F10 停止与失败恢复 | 取消进行中的草拟不写入版本；返回材料当前状态作为恢复入口 |
| AC08 局部接受、原件不变 | 建议保留 `base_text`；拒绝与撤销恢复原文；接受后仅该区块生效 |
| AC09 失败或取消保留数据 | 模型失败不创建版本；导出失败不写记录；草拟取消不写入版本；已有版本与已接受文本不受影响 |
| AC24 贡献确认 | 定稿要求 `contribution_confirmed = true` |
| AC27 DOCX 可打开且与文本一致 | 导出件按 `content` 区块生成；下载文件可打开且正文一致 |
| AC28 未确认只出未定稿 | `status != final` 时，导出件标记未定稿；`missing_fact_keys` 与 `stale_facts` 写入导出提示 |
| P0-02 私有数据隔离 | 其他账户读取材料、版本、导出件返回 `404` |
| D-30 模型事实访问授权 | 无授权返回 `422 fact_access_required`，不发起模型调用 |

## 10. 范围外

- 个人材料库（`PersonalDocument` / `DocumentVersion`）的上传、版本、有效期与跨事项复用。
- DOCX 或 PDF 原稿上传与解析。
- 材料删除、重命名与要求映射调整。
- 事项归档触发的版本冻结。
- 对外提交、回执登记与提交前复核。