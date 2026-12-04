# Pilot 助手页面

Pilot 助手位于全局侧边栏「Pilot 助手」，路由为 `/assistant`。页面提供持久化会话列表、流式回复、工具执行状态与写入操作确认卡片，并沿用当前事项作为对话上下文。

| 项目 | 内容 |
| :--- | :--- |
| 路由 | `/assistant`，名称 `assistant` |
| 入口 | 全局侧边栏，当前存在事项时附带 `?matter={id}` |
| 代码 | `frontend/src/modules/assistant/` |
| 后端协议 | [Pilot 助手会话服务](../backend/chat.md) |

## 1. 页面结构

桌面端为两栏：左侧 272 像素会话列表，右侧对话区。窄屏下会话列表变为横向滚动条，对话区占满宽度。

对话区包含：

- 顶部标题、当前事项上下文、待确认操作数量与删除会话按钮。
- 消息流：用户气泡、助手 Markdown 回复、只读工具结果行、写入操作卡片。
- 空状态建议问题；绑定事项与未绑定事项使用不同建议。
- 底部输入框，支持 Enter 发送、Shift+Enter 换行，输入法组合输入期间不触发发送。

`App.vue` 的侧边栏入口在存在当前事项时生成 `/assistant?matter={id}`，页面据此读取事项并作为新会话的上下文。

## 2. 会话与事项

`useAssistant` 读取路由查询参数 `matter`，校验为 UUID 后作为 `queryMatterId`。会话详情加载后，`contextMatterId` 优先使用会话保存的 `context_matter_id`，否则使用查询参数。

首条消息发送时，若当前没有会话，页面先调用 `POST /chat/conversations` 创建会话并绑定查询参数中的事项，再发送消息。路由中的事项标识变化时，页面开始新会话，避免把新事项的请求写入旧会话。

会话列表按最近更新排序。页面初始化时优先恢复最近会话；没有会话时保留空状态。删除当前会话后回到空状态。

## 3. 流式接收

助手消息通过 `fetch` 读取 SSE，不使用 Axios，以便逐块处理响应体：

1. `stream.ts` 发送 `POST /chat/conversations/{id}/messages`，携带 Cookie 与 `Accept: text/event-stream`。
2. `sse.ts` 把字节流解析为 `{event, data}`，处理跨块事件、CRLF、多行 data、注释与结尾残留块。
3. `contracts.ts` 用 Zod 校验每个已声明事件；未知事件忽略，已声明事件格式异常时终止本轮并展示错误。
4. `useAssistant` 把事件写入临时消息、工具行或操作卡片，流结束后重新读取会话详情，以服务端持久化结果替换临时状态。

用户消息在请求发出前以临时消息显示；助手文本按 `message_id` 增量拼接。工具调用先显示为「正在执行」，收到结果后显示条目数、状态或错误信息。

点击停止按钮会中止 `AbortController`，已生成的消息由服务端保留，页面在清理后重新读取会话。

## 4. 工具与操作卡片

只读工具在消息流中显示为独立工具行，展示中文工具名与结果摘要。错误结果使用失败样式并展示错误消息。

写入工具显示为操作卡片，包含工具名、操作摘要、参数键值、状态与执行结果。卡片状态：

| 状态 | 展示与操作 |
| :--- | :--- |
| `pending` | 显示「确认执行」与「拒绝」按钮 |
| `executing` | 显示执行中状态，按钮禁用 |
| `succeeded` | 显示执行结果摘要 |
| `failed` | 显示错误消息 |
| `rejected` | 显示已拒绝 |

确认与拒绝调用 `POST /chat/actions/{id}/confirm`、`POST /chat/actions/{id}/reject`，成功后用返回的操作更新卡片。同一时间只允许一个操作处于处理中；其他按钮保持禁用。顶部显示未决操作数量。

`presentation.ts` 维护工具名、参数名、集合结果摘要、参数展示与操作结果的映射；未知工具名与未知参数直接显示原始标识。

## 5. Markdown 与安全

助手回复使用 `markdown-it` 渲染，关闭原始 HTML 与图片，链接统一添加 `target="_blank"` 与 `rel="noopener noreferrer"`。渲染结果再经 DOMPurify 按白名单清洗，禁止 `img`、`iframe`、`object`、`embed`、`form`、`input`、`style` 与 `svg`。页面只对助手文本使用 `v-html`。

工具参数与结果按纯文本展示。

## 6. 认证与错误

流式请求携带现有服务端会话 Cookie。返回 `401` 时页面调用 `restoreSession()` 刷新登录态，用户重新登录后可继续使用。其他错误显示在输入框上方，不清空已加载的会话与消息。

标签页卸载时释放滚动监听、事件与进行中的流式请求。

## 7. 开发代理

`vite.config.ts` 为 `^/api/v1/chat/` 单独设置代理规则，读写超时为 600 秒，避免长回复被开发代理提前断开。生产部署的 SSE 反向代理配置见 [Docker 部署](../deployment.md)。