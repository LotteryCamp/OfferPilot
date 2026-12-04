# 模型事实访问授权接口

| 项目 | 内容 |
| :--- | :--- |
| 接口前缀 | `/api/v1` |
| 数据格式 | JSON，UTF-8 |
| 适用范围 | 多用户后端 |
| 业务契约 | [`api.md`](api.md) |
| 数据库迁移 | `0023_model_fact_access_consent.sql` |

## 1. 范围与约束

模型事实访问授权约束外部模型读取当前用户个人事实的行为。公开来源、事项目标与公开范围属于公开资料，始终可以发送给模型，不需要授权。

授权归属于当前用户，覆盖本人全部事项与全部模型处理用途：要求抽取、候选规划、材料草拟。授权不绑定服务商与模型；服务商与模型仅在授予前披露，更换模型服务后既有授权继续有效。

授权分为两种形态：

| 形态 | 触发条件 | 生效范围 | 期限 |
| :--- | :--- | :--- | :--- |
| 常驻授权 | 用户打开开关 | 当前用户全部事项与全部用途 | 直到用户关闭开关 |
| 临时同意 | 开关关闭时，用户为一次操作申请 | 绑定一个事项与一次运行或一次材料草拟 | 创建后 15 分钟内须绑定操作；绑定后仅对该次操作有效 |

常驻授权同一用户同时至多一条 `active` 记录，版本号在用户内递增。关闭开关会撤回常驻授权，并撤销全部未使用且未过期的临时同意。已绑定运行的临时同意在该次运行内继续有效，已经发送给模型的数据无法撤回。

本地规则自查始终使用当前用户的个人事实，不需要模型授权。只有模型请求中的事实内容受本授权约束。

当前授权版本为 `fact-access-v2`。版本变化后，旧版本常驻授权与临时同意不再生效；重新打开开关会撤回旧记录并按当前版本签发新授权，临时同意须重新申请。

## 2. 路径与资源

| 方法 | 路径 | 用途 |
| :--- | :--- | :--- |
| `GET` | `/api/v1/model-fact-access` | 读取开关状态、披露信息与当前常驻授权 |
| `PUT` | `/api/v1/model-fact-access` | 打开或关闭常驻授权 |
| `POST` | `/api/v1/model-fact-access-grants` | 开关关闭时申请一次临时同意 |
| `DELETE` | `/api/v1/model-fact-access-grants/{grant_id}` | 撤销尚未使用的临时同意 |

## 3. 读取授权状态

`GET /api/v1/model-fact-access`

响应 `200`：

```json
{
  "enabled": true,
  "disclosure": {
    "provider": "OpenAI 兼容模型服务",
    "model": "gpt-4.1-mini",
    "purposes": [
      "requirement_extraction",
      "candidate_planning",
      "material_drafting"
    ],
    "fact_categories": [
      "basic",
      "academic",
      "language",
      "certificate",
      "competition",
      "experience",
      "recommendation",
      "other"
    ],
    "consent_scope": "授权归属当前用户并覆盖本人全部事项与全部模型处理用途：要求抽取、候选规划、材料草拟。打开后不再逐次确认；关闭后停止依赖常驻授权的事实出站，并撤销未使用的临时同意。",
    "data_handling": "要求抽取仅发送事实键目录；候选规划发送事实键目录、事项相关事实值与后端自查结果；材料草拟发送所选事实值。公开来源、事项目标与公开范围始终发送，无需授权。模型服务按其自身数据处理条款处理请求。",
    "scope_version": "fact-access-v2"
  },
  "consent": {
    "consent_id": "e0000000-0000-4000-8000-000000000001",
    "fact_categories": [
      "basic",
      "academic",
      "language",
      "certificate",
      "competition",
      "experience",
      "recommendation",
      "other"
    ],
    "scope_version": "fact-access-v2",
    "status": "active",
    "version_no": 1,
    "created_at": "2026-09-09T01:00:00+00:00",
    "revoked_at": null
  }
}
```

`enabled` 为 `true` 时 `consent` 必为当前 `active` 常驻授权；关闭时为 `false`，`consent` 为 `null`。`disclosure` 用于授权前展示，服务商与模型名称反映读取时的服务端配置。

## 4. 打开与关闭常驻授权

`PUT /api/v1/model-fact-access`

请求体：

```json
{
  "enabled": true
}
```

打开时，服务端写入一条 `active` 常驻授权，覆盖全部八类事实与三个处理用途，并返回 `changed`。已有同版本 `active` 记录时直接返回该记录，`changed` 为 `false`。关闭后再打开产生新的 `version_no`。

关闭时，服务端撤回当前 `active` 常驻授权，并撤销当前用户尚未使用且未过期的临时同意。响应：

```json
{
  "enabled": false,
  "disclosure": {
    "provider": "OpenAI 兼容模型服务",
    "model": "gpt-4.1-mini",
    "purposes": [
      "requirement_extraction",
      "candidate_planning",
      "material_drafting"
    ],
    "fact_categories": [
      "basic",
      "academic",
      "language",
      "certificate",
      "competition",
      "experience",
      "recommendation",
      "other"
    ],
    "consent_scope": "授权归属当前用户并覆盖本人全部事项与全部模型处理用途：要求抽取、候选规划、材料草拟。打开后不再逐次确认；关闭后停止依赖常驻授权的事实出站，并撤销未使用的临时同意。",
    "data_handling": "要求抽取仅发送事实键目录；候选规划发送事实键目录、事项相关事实值与后端自查结果；材料草拟发送所选事实值。公开来源、事项目标与公开范围始终发送，无需授权。模型服务按其自身数据处理条款处理请求。",
    "scope_version": "fact-access-v2"
  },
  "consent": null,
  "changed": true,
  "revoked_grants": 1
}
```

`changed` 在撤回常驻授权或撤销至少一份临时同意时为 `true`。`revoked_grants` 只在关闭响应中返回，表示本次撤销的 `active` 临时同意数量。

## 5. 事实出站范围

授权只控制个人事实；公开来源、事项目标与公开范围在所有模式下都会发送。各用途发送的事实内容：

| 用途 | 发送内容 |
| :--- | :--- |
| `requirement_extraction` | 个人事实键目录：类别、事实键、标题、值类型。不发送事实值。 |
| `candidate_planning` | 事实键目录、要求引用到的事实值、后端规则自查结果（四态、原因、缺失字段）。运行级 `confirmed_facts` 在授权下按同一规则进入目录与事实值。 |
| `material_drafting` | 用户为本次草拟选定的已确认事实值。 |

候选规划只发送要求实际引用的事实键对应的值；未引用的事实值不出站。`persist_candidate_artifacts` 不发起外部请求，但写入前复核同一授权。

未授权时，模型请求不包含事实键目录、事实值与自查结果；公开来源、目标与公开范围仍正常发送。

## 6. 申请临时同意

`POST /api/v1/model-fact-access-grants`

仅当常驻授权关闭时可以申请；常驻授权开启时返回 `409 fact_access_standing_active`。

请求体：

| 字段 | 类型 | 必填 | 约束 |
| :--- | :--- | :--- | :--- |
| `operation_type` | string | 是 | `agent_run` 或 `material_draft` |
| `operation_ref` | UUID | 是 | 本人当前事项标识 |
| `fact_ids` | UUID[] | 条件 | `material_draft` 必填；`agent_run` 不得提供 |

`agent_run` 的临时同意覆盖该事项相关事实，事实范围记为 `{"mode": "matter_relevant"}`，类别为全部八类。`material_draft` 必须指定至少一条本人有效事实，服务端按所选事实推导类别，事实范围记为 `{"mode": "fact_ids", "fact_ids": [...]}`。

响应 `200`：

```json
{
  "grant": {
    "grant_id": "e0000000-0000-4000-8000-000000000002",
    "operation_type": "agent_run",
    "operation_ref": "a0000000-0000-4000-8000-000000000001",
    "fact_categories": [
      "basic",
      "academic",
      "language",
      "certificate",
      "competition",
      "experience",
      "recommendation",
      "other"
    ],
    "fact_scope": {
      "mode": "matter_relevant"
    },
    "scope_version": "fact-access-v2",
    "status": "active",
    "expires_at": "2026-09-09T01:15:00+00:00",
    "bound_operation_id": null,
    "created_at": "2026-09-09T01:00:00+00:00",
    "used_at": null
  }
}
```

临时同意须在创建后 15 分钟内绑定操作，绑定后状态转为 `used`。同一用户同一运行标识至多绑定一份临时同意。绑定后的授权仅供该次运行使用，可覆盖要求抽取、候选规划和候选保存；后续的新运行与恢复操作不能复用它。

### 6.1 使用临时同意

创建 Agent 运行或发起材料草拟时，服务端核对临时同意的所有者、状态、有效期、授权版本、操作类型与操作事项。通过后在同一事务内将状态写为 `used`，记录 `bound_operation_id`（Agent 运行标识或材料草拟幂等键）与 `used_at`。

以下情况返回 `422 fact_access_grant_invalid`，且不创建运行或材料草拟：

- 临时同意已使用、已过期或已撤销；
- 授权版本与当前版本不一致；
- 操作类型或事项不匹配。

临时同意不存在或不属于当前用户时返回 `404 fact_access_grant_not_found`。

### 6.2 撤销临时同意

`DELETE /api/v1/model-fact-access-grants/{grant_id}`

未过期的 `active` 记录转为 `revoked`，响应中的 `revoked` 为 `true`。已使用记录返回 `409 fact_access_grant_used`。已撤销或已过期记录分别返回 `revoked` 或 `expired` 状态，`revoked` 字段为 `false`。

## 7. Agent 运行接入

`POST /api/v1/matters/{matter_id}/agent-runs` 可选字段 `fact_access_grant_id` 指定本次运行的临时同意。交互客户端提交 `expected_fact_access_mode`（`none`、`standing` 或 `temporary`）；服务端在创建运行的授权锁内核对实际模式，不一致时返回 `409 fact_access_mode_changed`，不创建运行或消费同意。按原 `operation_id` 直接返回已保存运行时不校验此字段。省略时沿用下表的选择规则。

| 状态 | 运行模式 | 模型读取个人事实 | 运行创建 |
| :--- | :--- | :--- | :--- |
| 常驻授权开启 | `standing` | 全部个人事实对三个用途可用 | 绑定当前常驻授权，不消费临时同意 |
| 常驻授权关闭且提供临时同意 | `temporary` | 按临时同意覆盖的类别读取 | 先消费临时同意，再创建运行 |
| 常驻授权关闭且未提供临时同意 | `none` | 不读取个人事实 | 直接创建运行 |

`standing` 与 `temporary` 模式下，运行读取当前用户全部有效事实用于本地自查，并按用途向模型发送第 5 节规定的内容。`none` 模式下，本地自查仍使用全部有效事实，模型请求不包含个人事实。

运行响应增加：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `fact_access_mode` | string | `none`、`standing` 或 `temporary` |
| `fact_access_grant_id` | string \| null | `temporary` 模式下为本次使用的临时同意标识 |

临时同意在创建运行前消费失败时，接口返回对应错误，不创建运行。常驻授权在运行过程中关闭时，后续依赖该授权的模型调用按 `FACT_ACCESS_REQUIRED_OR_REVOKED` 失败。重新开启开关签发的新授权仅供后续新建运行使用；已经发送的数据无法撤回。

## 8. 出站网关校验

Agent 运行的模型请求经 `ToolGateway` 进入统一出口，材料草拟在专用非池化连接上取得同一组会话级共享锁后调用模型。携带个人事实的调用按当前运行或材料草拟绑定的授权与实际类别核对：

- `standing`：运行创建时绑定的常驻授权仍为 `active`，披露版本匹配且类别覆盖本次发送类别。
- `temporary`：当前运行绑定的临时同意仍为 `used`，披露版本匹配且类别覆盖本次发送类别。

任一授权条件成立，且运行的事实快照与当前有效事实版本一致时，才允许个人事实或其自查结果出站。缺少授权时返回 `FACT_ACCESS_REQUIRED_OR_REVOKED`；事实已变更时返回 `VERSION_CONFLICT`。无授权运行只发送公开资料，不受这两项出站校验限制。

统一出口在专用非池化连接上取得会话级共享锁，并在短事务内校验授权与事实版本。校验事务在出站前结束；共享锁随专用连接保留至同步模型调用结束。关闭常驻授权、修改或停用事实与出站校验使用互斥的锁；已进入模型调用时，同一用户的对应写入等待该调用结束。变更提交后，后续模型调用读取新的授权状态与事实版本。候选保存也会复核授权，并在写入事务内校验事实版本。

## 9. 错误

| HTTP | `code` | 说明 |
| :--- | :--- | :--- |
| 401 | `authentication_required` | 缺少有效登录会话 |
| 404 | `fact_access_grant_not_found` | 临时同意不存在或不属于当前用户 |
| 409 | `fact_access_standing_active` | 常驻授权已开启，不能申请临时同意 |
| 409 | `fact_access_grant_used` | 尝试撤销已使用的临时同意 |
| 422 | `fact_access_grant_invalid` | 临时同意无效、过期、已使用或与操作不匹配 |

## 10. 演示限制

- 常驻授权不提供到期时间、按用途分别授予或授权历史列表。
- 临时同意只在常驻授权关闭时申请，覆盖一次操作。Agent 运行与材料草拟均已接入。
- 授权不绑定服务商或模型。
- 关闭授权只影响后续模型调用；已发出的外部请求由模型服务按其数据处理条款处理。