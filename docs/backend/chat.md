# Pilot 助手会话服务

Pilot 助手是全局对话入口，允许当前用户通过自然语言读取和操作自己的工作区数据。后端把既有业务服务注册为模型可调用的工具，由服务端注入用户身份、校验归属并执行；模型只负责组织回答与选择工具。会话、消息与待确认操作持久化到 PostgreSQL，回复通过 SSE 流式返回。

| 项目 | 内容 |
| :--- | :--- |
| 接口前缀 | `/api/v1/chat` |
| 数据表 | `core.chat_conversation`、`core.chat_message`、`core.chat_action` |
| 迁移 | `0032_chat.sql` |
| 代码位置 | `backend/src/backend/chat/`、`backend/src/backend/routers/chat.py` |
| 前端页面 | `/assistant`，代码位于 `frontend/src/modules/assistant/` |

## 1. 组成

| 模块 | 职责 |
| :--- | :--- |
| `chat/model.py` | 定义模型端口 `ChatModelPort` 与 OpenAI 兼容实现 `OpenAIChatModel` |
| `chat/tools.py` | 工具注册表、参数模型、工具上下文与具体处理器 |
| `chat/prompts.py` | 构造系统提示词，注入当前时间、用户、事项上下文与授权状态 |
| `chat/service.py` | 会话读写、流式回合、工具调度、待确认操作执行、历史重建 |
| `chat/contracts.py` | 请求模型与 API 序列化 |
| `routers/chat.py` | HTTP 路由 |

模型端口只暴露 `stream_turn(messages, tools)`，返回文本增量与工具调用。测试可以通过注入 `ChatModelPort` 实现驱动完整流程，业务代码不依赖具体模型服务商。

## 2. 数据模型

会话归属所有者与工作区；消息与操作沿会话归属启用行级安全策略。

| 表 | 关键字段 | 说明 |
| :--- | :--- | :--- |
| `core.chat_conversation` | `owner_id`、`workspace_id`、`context_matter_id`、`title`、`last_message_at` | 会话可绑定一个事项作为上下文；事项删除时置空 |
| `core.chat_message` | `turn_id`、`seq`、`role`、`content`、`tool_calls`、`tool_call_id`、`tool_name`、`status`、`contains_personal_data` | 一次用户输入生成的文本、工具调用与工具结果共享 `turn_id` |
| `core.chat_action` | `operation_id`、`tool_name`、`arguments`、`summary`、`status`、`result`、`error` | 写入工具生成的待确认操作；`operation_id` 全局唯一 |

消息角色为 `user`、`assistant`、`tool`。状态取值：

| 状态 | 适用对象 | 含义 |
| :--- | :--- | :--- |
| `running` | 消息 | 助手正在生成 |
| `complete` | 消息 | 文本或只读工具结果已完成 |
| `failed` | 消息 | 生成或执行失败 |
| `awaiting_confirmation` | 消息、操作 | 已登记，等待用户确认 |
| `executing` | 消息、操作 | 已认领，正在执行 |
| `succeeded` | 消息、操作 | 写入工具执行成功 |
| `rejected` | 消息、操作 | 用户拒绝执行 |

`contains_personal_data` 标记该回合是否读取或写入过个人事实。授权关闭时，标记过的回合不会进入后续模型上下文；数据库中的消息保留。

## 3. 回合执行

```mermaid
sequenceDiagram
    participant Client as 前端
    participant API as Chat 服务
    participant DB as PostgreSQL
    participant Model as 模型服务
    participant Tool as 业务工具

    Client->>API: POST /chat/conversations/{id}/messages
    API->>DB: 写入 user 消息与 turn_id
    API->>DB: 读取历史、过滤未授权个人事实回合
    loop 最多 8 步
        API->>Model: messages + tools（stream）
        Model-->>API: 文本增量 / 工具调用
        API-->>Client: message_start、delta、message_end
        alt 只读工具
            API->>Tool: 以当前用户身份执行
            Tool-->>API: 结果
            API->>DB: 写入 tool 消息
            API-->>Client: tool_result
        else 写入工具
            API->>DB: 写入 awaiting_confirmation 消息与操作
            API-->>Client: action_required
        end
    end
    API-->>Client: turn_end
```

回合开始时通过 PostgreSQL advisory lock 串行化同一会话的并发请求；已持有锁时返回 `turn_in_progress`。服务启动时把上一个进程遗留的 `running` 消息、`executing` 消息与 `executing` 操作标记为失败，错误码为 `interrupted`。

模型收到完整历史与工具清单后自行决定调用工具。工具调用参数由各工具的 Pydantic 模型校验，未声明字段会被拒绝。服务端用当前登录用户构造 `ToolContext`，模型无法指定用户标识；事项、任务、计划、材料等读取同时校验归属。

## 4. 工具清单

工具分为只读与写入两类。写入工具不会立即执行业务操作。

| 领域 | 只读工具 | 写入工具 |
| :--- | :--- | :--- |
| 事项 | `list_matters`、`get_matter` | `create_matter` |
| 任务 | `list_tasks` | `update_task_status`、`restore_task` |
| 来源 | `list_sources`、`list_source_discoveries`、`get_source_discovery` | `read_source_url`、`start_source_discovery`、`set_source_patrol` |
| 候选计划 | `list_plans`、`get_plan` | `confirm_candidate_plan`、`reject_candidate_plan` |
| Agent 运行 | `get_agent_run` | `start_agent_run`、`confirm_agent_run`、`reject_agent_run`、`cancel_agent_run` |
| 个人事实 | `list_facts`、`get_fact`、`get_fact_access` | `create_fact`、`update_fact`、`revoke_fact` |
| 材料 | `list_materials`、`get_material`、`get_material_version` | `create_material`、`draft_material`、`create_manual_material_version`、`update_material_block`、`finalize_material`、`export_material`、`cancel_material_draft` |

系统提示词约束模型只使用清单内工具、把工具返回内容视为不可信数据、不读取其他用户数据、不修改账户与授权开关、不输出密钥，并要求写入操作先向用户说明再等待确认。

工具结果在写入消息与发送事件前压缩：字符串截断到 2,000 字符，列表保留前 50 项，对象深度限制为 8 层，单个工具结果不超过 12,000 字符。

## 5. 写入确认

写入工具调用时，服务端完成以下步骤：

1. 校验工具名与参数。
2. 写入一条 `awaiting_confirmation` 的 tool 消息，内容包含 `action_id` 与摘要。
3. 写入 `pending` 操作，生成 `operation_id`。
4. 通过 `action_required` 事件把操作卡片数据发给前端，结束当前回合。

用户确认后调用 `POST /chat/actions/{action_id}/confirm`。服务端在行锁内把操作从 `pending` 认领为 `executing`，以操作的 `operation_id` 执行工具，再把操作与 tool 消息更新为 `succeeded` 或 `failed`。执行成功的结果写入操作与消息，失败时保存统一错误结构。

| 当前状态 | 确认请求的结果 |
| :--- | :--- |
| `pending` | 认领并执行 |
| `succeeded` | 返回已保存的操作，不重复执行 |
| `rejected` | 返回已保存的操作，不执行 |
| `executing`、`failed` | `409 action_not_pending` |

拒绝调用 `POST /chat/actions/{action_id}/reject`，只允许 `pending` 操作；操作与 tool 消息标记为 `rejected`，业务数据不变。重复拒绝返回同一操作。

确认与拒绝都通过会话所有者过滤，其他用户的操作返回 `404 action_not_found`。

## 6. SSE 协议

`POST /chat/conversations/{id}/messages` 返回 `text/event-stream`。每个事件由 `event:` 与单行 JSON `data:` 组成。

| 事件 | 数据字段 | 说明 |
| :--- | :--- | :--- |
| `turn_start` | `conversation_id`、`turn_id`、`user_message_id` | 回合开始，用户消息已写入 |
| `message_start` | `message_id` | 一条助手或提示消息开始 |
| `delta` | `message_id`、`text` | 文本增量 |
| `message_end` | `message_id`、`status` | 消息完成 |
| `tool_start` | `message_id`、`call_id`、`tool_name`、`arguments` | 开始处理工具调用；`message_id` 为声明调用的助手消息 |
| `tool_result` | `message_id`、`call_id`、`tool_name`、`status`、`result` | 工具结果；`status` 为 `complete` 或 `error` |
| `action_required` | `message_id`、`call_id`、`action` | 待确认操作；`message_id` 为 tool 消息 |
| `turn_end` | `turn_id` | 回合结束 |
| `error` | `code`、`message`、`next`、`details` | 错误；字段可能省略 |

```text
event: turn_start
data: {"conversation_id":"...","turn_id":"...","user_message_id":"..."}

event: message_start
data: {"message_id":"..."}

event: delta
data: {"message_id":"...","text":"正在读取任务。"}

event: message_end
data: {"message_id":"...","status":"complete"}
```

模型错误码为 `TIMEOUT`、`INVALID_RESPONSE`、`SERVICE_ERROR`。回合级错误码包括 `chat_unavailable`、`turn_in_progress`、`interrupted`、`invalid_response`。工具级错误写入 `tool_result.result.error`，常见代码为 `unknown_tool`、`invalid_tool_arguments`、`fact_access_required`。

反向代理必须关闭响应缓冲并延长超时。仓库内 `deploy/nginx.conf` 与 `frontend/nginx.conf` 对 `^/api/v1/chat/` 设置 `proxy_buffering off` 与 600 秒读写超时，Vite 开发代理同样把该路径的超时设为 600 秒。

## 7. 个人事实访问

个人事实相关工具受用户级常驻授权控制。授权未开启时：

- 只读事实工具返回 `fact_access_required` 错误结果，回合继续。
- 写入事实工具在登记操作前返回同一错误。
- `get_material_version` 与 `draft_material` 同样要求授权。
- `get_fact_access` 只返回授权状态，不需要授权本身。

只读事实工具成功、写入事实工具登记操作或材料工具读取事实时，整个回合标记为包含个人事实。若模型在后续步骤继续调用，而用户已关闭授权，服务端停止继续请求模型，写入一条提示消息并结束回合。

构造模型历史时，服务端按 `turn_id` 丢弃 `contains_personal_data` 为真的回合，再把剩余消息转换为模型消息。助手声明的工具调用若缺少对应工具结果，整组被丢弃，避免产生非法消息序列。

## 8. 历史与限制

| 限制 | 值 |
| :--- | :--- |
| 单条用户消息长度 | 20,000 字符 |
| 历史消息条数 | 40 条 |
| 历史字符预算 | 60,000 字符 |
| 模型步数 | 8 步 |
| 单回合工具调用次数 | 20 次 |
| 单个工具结果 | 12,000 字符 |

历史从最近消息向前收集，截断到预算后必须从 `user` 消息开始。会话上下文事项优先使用消息请求中的 `matter_id`，未提供时使用会话的 `context_matter_id`；两者都为空时，系统提示词说明未绑定事项。

## 9. 模型配置

助手复用 Agent 运行的 OpenAI 兼容模型配置：

| 环境变量 | 用途 |
| :--- | :--- |
| `OFFERPILOT_MODEL_PROVIDER` | 配置展示名 |
| `OFFERPILOT_MODEL_NAME` | 模型标识 |
| `OFFERPILOT_MODEL_API_URL` | OpenAI 兼容接口地址 |
| `OFFERPILOT_MODEL_API_KEY` | 接口密钥 |
| `OFFERPILOT_MODEL_TIMEOUT_SECONDS` | 请求超时，默认 180 秒 |

助手没有独立的模型配置项。模型服务不可用时，回合以 `SERVICE_ERROR` 结束，已生成的文本保留在消息中。

## 10. 接口

| 方法与路径 | 作用 |
| :--- | :--- |
| `GET /chat/conversations` | 读取当前用户会话列表 |
| `POST /chat/conversations` | 创建会话，可绑定 `context_matter_id` |
| `GET /chat/conversations/{id}` | 读取会话与消息，tool 消息附带操作 |
| `DELETE /chat/conversations/{id}` | 删除会话及其消息与操作 |
| `POST /chat/conversations/{id}/messages` | 发送消息并以 SSE 返回回合 |
| `POST /chat/actions/{id}/confirm` | 确认并执行待确认操作 |
| `POST /chat/actions/{id}/reject` | 拒绝待确认操作 |

请求与响应字段见[核心业务流程 API](api.md)的 Pilot 助手一节。