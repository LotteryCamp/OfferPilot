import { http } from '../../shared/http'
import {
  parseActionResponse,
  parseConversation,
  parseConversationDetail,
  parseConversationList,
  type ChatAction,
  type ChatConversation,
  type ChatMessage,
} from './contracts'

export interface ConversationDetail {
  conversation: ChatConversation
  messages: ChatMessage[]
}

export async function listConversations(signal?: AbortSignal): Promise<ChatConversation[]> {
  const { data } = await http.get<unknown>('/chat/conversations', { signal })
  return parseConversationList(data)
}

export async function createConversation(
  contextMatterId: string | null,
  signal?: AbortSignal,
): Promise<ChatConversation> {
  const { data } = await http.post<unknown>(
    '/chat/conversations',
    { context_matter_id: contextMatterId },
    { signal },
  )
  return parseConversation(data)
}

export async function readConversation(
  conversationId: string,
  signal?: AbortSignal,
): Promise<ConversationDetail> {
  const { data } = await http.get<unknown>(
    `/chat/conversations/${encodeURIComponent(conversationId)}`,
    { signal },
  )
  return parseConversationDetail(data)
}

export async function deleteConversation(conversationId: string): Promise<void> {
  await http.delete(`/chat/conversations/${encodeURIComponent(conversationId)}`)
}

export async function confirmAction(actionId: string): Promise<ChatAction> {
  const { data } = await http.post<unknown>(
    `/chat/actions/${encodeURIComponent(actionId)}/confirm`,
    undefined,
    { timeout: 600_000 },
  )
  return parseActionResponse(data)
}

export async function rejectAction(actionId: string): Promise<ChatAction> {
  const { data } = await http.post<unknown>(`/chat/actions/${encodeURIComponent(actionId)}/reject`)
  return parseActionResponse(data)
}
