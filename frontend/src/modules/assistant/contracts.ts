import { z } from 'zod'

export const chatRoleSchema = z.enum(['user', 'assistant', 'tool'])
export const chatMessageStatusSchema = z.enum([
  'running',
  'complete',
  'failed',
  'awaiting_confirmation',
  'executing',
  'succeeded',
  'rejected',
])
export const chatActionStatusSchema = z.enum([
  'pending',
  'executing',
  'succeeded',
  'failed',
  'rejected',
])

export const toolCallSchema = z.object({
  id: z.string(),
  name: z.string(),
  arguments: z.record(z.string(), z.unknown()),
})

export const chatActionSchema = z.object({
  id: z.string().uuid(),
  conversation_id: z.string().uuid(),
  assistant_message_id: z.string().uuid(),
  tool_message_id: z.string().uuid(),
  tool_call_id: z.string(),
  tool_name: z.string(),
  arguments: z.record(z.string(), z.unknown()),
  summary: z.string(),
  status: chatActionStatusSchema,
  result: z.unknown().nullable(),
  error: z.record(z.string(), z.unknown()).nullable(),
  created_at: z.string(),
  decided_at: z.string().nullable(),
})

export const chatMessageSchema = z.object({
  id: z.string().uuid(),
  conversation_id: z.string().uuid(),
  turn_id: z.string().uuid(),
  seq: z.number().int(),
  role: chatRoleSchema,
  content: z.string(),
  tool_calls: z.array(toolCallSchema),
  tool_call_id: z.string().nullable(),
  tool_name: z.string().nullable(),
  status: chatMessageStatusSchema,
  error: z.record(z.string(), z.unknown()).nullable(),
  created_at: z.string(),
  action: chatActionSchema.nullable(),
})

export const chatConversationSchema = z.object({
  id: z.string().uuid(),
  context_matter_id: z.string().uuid().nullable(),
  title: z.string(),
  created_at: z.string(),
  updated_at: z.string(),
  last_message_at: z.string().nullable(),
})

export type ChatRole = z.infer<typeof chatRoleSchema>
export type ChatMessageStatus = z.infer<typeof chatMessageStatusSchema>
export type ChatActionStatus = z.infer<typeof chatActionStatusSchema>
export type ChatAction = z.infer<typeof chatActionSchema>
export type ChatMessage = z.infer<typeof chatMessageSchema>
export type ChatConversation = z.infer<typeof chatConversationSchema>

const conversationListSchema = z.object({ conversations: z.array(chatConversationSchema) })
const conversationSchema = z.object({ conversation: chatConversationSchema })
const conversationDetailSchema = z.object({
  conversation: chatConversationSchema,
  messages: z.array(chatMessageSchema),
})
const actionResponseSchema = z.object({ action: chatActionSchema })

export function parseConversationList(data: unknown): ChatConversation[] {
  return conversationListSchema.parse(data).conversations
}

export function parseConversation(data: unknown): ChatConversation {
  return conversationSchema.parse(data).conversation
}

export function parseConversationDetail(data: unknown): {
  conversation: ChatConversation
  messages: ChatMessage[]
} {
  return conversationDetailSchema.parse(data)
}

export function parseActionResponse(data: unknown): ChatAction {
  return actionResponseSchema.parse(data).action
}

const turnStartSchema = z.object({
  conversation_id: z.string().uuid(),
  turn_id: z.string().uuid(),
  user_message_id: z.string().uuid(),
})
const messageStartSchema = z.object({ message_id: z.string().uuid() })
const deltaSchema = z.object({ message_id: z.string().uuid(), text: z.string() })
const messageEndSchema = z.object({
  message_id: z.string().uuid(),
  status: z.string(),
})
const toolStartSchema = z.object({
  message_id: z.string().uuid(),
  call_id: z.string(),
  tool_name: z.string(),
  arguments: z.record(z.string(), z.unknown()),
})
const toolResultSchema = z.object({
  message_id: z.string().uuid(),
  call_id: z.string(),
  tool_name: z.string(),
  status: z.string(),
  result: z.unknown(),
})
const actionRequiredSchema = z.object({
  message_id: z.string().uuid(),
  call_id: z.string(),
  action: chatActionSchema,
})
const turnEndSchema = z.object({ turn_id: z.string().uuid() })
const errorSchema = z.object({
  code: z.string(),
  message: z.string(),
  next: z.string().nullable().optional(),
  details: z.unknown().optional(),
})

export type AssistantEvent =
  | { type: 'turn_start'; data: z.infer<typeof turnStartSchema> }
  | { type: 'message_start'; data: z.infer<typeof messageStartSchema> }
  | { type: 'delta'; data: z.infer<typeof deltaSchema> }
  | { type: 'message_end'; data: z.infer<typeof messageEndSchema> }
  | { type: 'tool_start'; data: z.infer<typeof toolStartSchema> }
  | { type: 'tool_result'; data: z.infer<typeof toolResultSchema> }
  | { type: 'action_required'; data: z.infer<typeof actionRequiredSchema> }
  | { type: 'turn_end'; data: z.infer<typeof turnEndSchema> }
  | { type: 'error'; data: z.infer<typeof errorSchema> }

export function parseAssistantEvent(event: string, data: unknown): AssistantEvent | null {
  switch (event) {
    case 'turn_start':
      return eventResult('turn_start', turnStartSchema, data)
    case 'message_start':
      return eventResult('message_start', messageStartSchema, data)
    case 'delta':
      return eventResult('delta', deltaSchema, data)
    case 'message_end':
      return eventResult('message_end', messageEndSchema, data)
    case 'tool_start':
      return eventResult('tool_start', toolStartSchema, data)
    case 'tool_result':
      return eventResult('tool_result', toolResultSchema, data)
    case 'action_required':
      return eventResult('action_required', actionRequiredSchema, data)
    case 'turn_end':
      return eventResult('turn_end', turnEndSchema, data)
    case 'error':
      return eventResult('error', errorSchema, data)
    default:
      return null
  }
}

function eventResult<T extends AssistantEvent['type'], S extends z.ZodType>(
  type: T,
  schema: S,
  data: unknown,
): Extract<AssistantEvent, { type: T }> {
  const parsed = schema.safeParse(data)
  if (!parsed.success) throw new Error(`助手事件 ${type} 数据格式异常`)
  return { type, data: parsed.data } as unknown as Extract<AssistantEvent, { type: T }>
}
