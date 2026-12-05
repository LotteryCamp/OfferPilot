import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useWorkspace } from '../../app/useWorkspace'
import { isMatterId } from '../../router/paths'
import { useAuthStore } from '../auth/store'
import type { Matter } from '../matters/types'
import * as api from './api'
import type { AssistantEvent, ChatAction, ChatConversation, ChatMessage } from './contracts'
import { AssistantApiError, streamAssistant } from './stream'

export type LiveToolStatus = 'running' | 'complete' | 'error' | 'awaiting_confirmation'

export interface LiveTool {
  callId: string
  toolName: string
  arguments: Record<string, unknown>
  status: LiveToolStatus
  result: unknown
  action: ChatAction | null
}

export interface AssistantProblem {
  code: string
  message: string
  next?: string | null
}

export function useAssistant() {
  const route = useRoute()
  const workspace = useWorkspace()
  const auth = useAuthStore()

  const conversations = ref<ChatConversation[]>([])
  const conversation = ref<ChatConversation | null>(null)
  const messages = ref<ChatMessage[]>([])
  const liveTools = ref<LiveTool[]>([])
  const liveActions = ref<ChatAction[]>([])
  const draft = ref('')
  const loading = ref(false)
  const loadingDetail = ref(false)
  const sending = ref(false)
  const actionBusy = ref<string | null>(null)
  const problem = ref<AssistantProblem | null>(null)
  const matter = ref<Matter | null>(null)
  const matterProblem = ref('')

  let streamController: AbortController | undefined
  let detailController: AbortController | undefined
  let matterController: AbortController | undefined
  let detailGeneration = 0
  let optimisticUserId = ''
  let activeTurnId = ''
  let localSeq = 0

  const queryMatterId = computed(() => {
    const value = route.query.matter
    return typeof value === 'string' && isMatterId(value) ? value.toLowerCase() : null
  })

  const contextMatterId = computed(() =>
    conversation.value ? conversation.value.context_matter_id : queryMatterId.value,
  )

  watch(
    contextMatterId,
    (value) => {
      void loadMatter(value)
    },
    { immediate: true },
  )

  const allActions = computed(() => {
    const result: ChatAction[] = []
    for (const message of messages.value) {
      if (message.action) result.push(message.action)
    }
    for (const action of liveActions.value) {
      if (!result.some((item) => item.id === action.id)) result.push(action)
    }
    return result
  })

  const unresolvedActions = computed(() =>
    allActions.value.filter(
      (action) => action.status === 'pending' || action.status === 'executing',
    ),
  )
  const pendingActions = computed(() =>
    allActions.value.filter((action) => action.status === 'pending'),
  )

  const canSend = computed(
    () =>
      draft.value.trim().length > 0 &&
      !sending.value &&
      !loadingDetail.value &&
      unresolvedActions.value.length === 0,
  )

  const empty = computed(() => !conversation.value || (!messages.value.length && !sending.value))

  async function initialize() {
    await loadConversations()
    if (!queryMatterId.value && conversations.value.length) {
      await selectConversation(conversations.value[0].id)
    }
  }

  async function loadConversations() {
    loading.value = true
    try {
      conversations.value = await api.listConversations()
      if (
        conversation.value &&
        !conversations.value.some((item) => item.id === conversation.value?.id)
      ) {
        clearConversation()
      }
    } catch (cause) {
      problem.value = describe(cause)
    } finally {
      loading.value = false
    }
  }

  async function selectConversation(conversationId: string) {
    if (sending.value) return
    detailController?.abort()
    const controller = new AbortController()
    detailController = controller
    const generation = ++detailGeneration
    loadingDetail.value = true
    problem.value = null
    try {
      const detail = await api.readConversation(conversationId, controller.signal)
      if (generation !== detailGeneration) return
      conversation.value = detail.conversation
      messages.value = detail.messages
      liveTools.value = []
      liveActions.value = []
      draft.value = ''
    } catch (cause) {
      if (!isAbort(cause)) problem.value = describe(cause)
    } finally {
      if (generation === detailGeneration) loadingDetail.value = false
    }
  }

  function startNewConversation() {
    if (sending.value) return
    detailController?.abort()
    detailGeneration += 1
    clearConversation()
    loadingDetail.value = false
    problem.value = null
    draft.value = ''
    if (queryMatterId.value && conversations.value.length) {
      void loadMatter(queryMatterId.value)
    }
  }

  async function send() {
    const content = draft.value.trim()
    if (!content || !canSend.value) return
    const controller = new AbortController()
    streamController = controller
    problem.value = null
    sending.value = true

    try {
      if (!conversation.value) {
        const created = await api.createConversation(queryMatterId.value, controller.signal)
        conversation.value = created
        conversations.value = [
          created,
          ...conversations.value.filter((item) => item.id !== created.id),
        ]
      }
      const current = conversation.value
      if (!current) return
      controller.signal.throwIfAborted()

      draft.value = ''
      liveTools.value = []
      liveActions.value = []
      optimisticUserId = crypto.randomUUID()
      activeTurnId = crypto.randomUUID()
      messages.value.push(
        syntheticMessage({
          id: optimisticUserId,
          conversationId: current.id,
          turnId: activeTurnId,
          role: 'user',
          content,
        }),
      )

      await streamAssistant(
        `/chat/conversations/${encodeURIComponent(current.id)}/messages`,
        { content, matter_id: contextMatterId.value },
        handleEvent,
        controller.signal,
      )
    } catch (cause) {
      if (!controller.signal.aborted) {
        if (cause instanceof AssistantApiError && cause.status === 401) {
          await auth.restoreSession()
        }
        if (!isAbort(cause)) problem.value = describe(cause)
      }
    } finally {
      const refresh = reloadConversation()
      sending.value = false
      streamController = undefined
      await refresh
    }
  }

  function stop() {
    if (!streamController || streamController.signal.aborted) return
    streamController.abort()
    problem.value = { code: 'stopped', message: '已停止生成。' }
  }

  async function reloadConversation() {
    const current = conversation.value
    if (!current) return
    detailController?.abort()
    const controller = new AbortController()
    detailController = controller
    const generation = ++detailGeneration
    loadingDetail.value = true
    try {
      const detail = await api.readConversation(current.id, controller.signal)
      if (generation !== detailGeneration) return
      conversation.value = detail.conversation
      messages.value = detail.messages
      liveTools.value = []
      liveActions.value = []
      const index = conversations.value.findIndex((item) => item.id === detail.conversation.id)
      if (index >= 0) conversations.value[index] = detail.conversation
    } catch (cause) {
      if (!controller.signal.aborted && !isAbort(cause) && !problem.value)
        problem.value = describe(cause)
    } finally {
      if (generation === detailGeneration) loadingDetail.value = false
    }
  }

  async function confirmAction(action: ChatAction) {
    if (actionBusy.value || action.status !== 'pending') return
    await decide(action, 'confirm')
  }

  async function rejectAction(action: ChatAction) {
    if (actionBusy.value || action.status !== 'pending') return
    await decide(action, 'reject')
  }

  async function decide(action: ChatAction, decision: 'confirm' | 'reject') {
    actionBusy.value = action.id
    problem.value = null
    applyAction({ ...action, status: 'executing' })
    try {
      const updated =
        decision === 'confirm'
          ? await api.confirmAction(action.id)
          : await api.rejectAction(action.id)
      applyAction(updated)
      await reloadConversation()
      await loadConversations()
    } catch (cause) {
      problem.value = describe(cause)
      await reloadConversation()
    } finally {
      actionBusy.value = null
    }
  }

  async function deleteCurrent() {
    const current = conversation.value
    if (!current || sending.value) return
    if (!window.confirm('删除这段对话及其全部消息？此操作不可撤销。')) return
    try {
      await api.deleteConversation(current.id)
      conversations.value = conversations.value.filter((item) => item.id !== current.id)
      clearConversation()
      if (conversations.value.length) {
        await selectConversation(conversations.value[0].id)
      }
    } catch (cause) {
      problem.value = describe(cause)
    }
  }

  function clearConversation() {
    conversation.value = null
    messages.value = []
    liveTools.value = []
    liveActions.value = []
    optimisticUserId = ''
    activeTurnId = ''
  }

  function handleEvent(event: AssistantEvent) {
    switch (event.type) {
      case 'turn_start': {
        activeTurnId = event.data.turn_id
        const optimistic = messages.value.find((item) => item.id === optimisticUserId)
        if (optimistic) {
          optimistic.id = event.data.user_message_id
          optimistic.turn_id = event.data.turn_id
        }
        optimisticUserId = ''
        return
      }
      case 'message_start': {
        if (!messages.value.some((item) => item.id === event.data.message_id)) {
          messages.value.push(
            syntheticMessage({
              id: event.data.message_id,
              conversationId: conversation.value?.id ?? '',
              turnId: activeTurnId,
              role: 'assistant',
              content: '',
              status: 'running',
            }),
          )
        }
        return
      }
      case 'delta': {
        const message = messages.value.find((item) => item.id === event.data.message_id)
        if (message) message.content += event.data.text
        return
      }
      case 'message_end': {
        const message = messages.value.find((item) => item.id === event.data.message_id)
        if (message) message.status = 'complete'
        return
      }
      case 'tool_start': {
        liveTools.value.push({
          callId: event.data.call_id,
          toolName: event.data.tool_name,
          arguments: event.data.arguments,
          status: 'running',
          result: null,
          action: null,
        })
        return
      }
      case 'tool_result': {
        const tool = liveTools.value.find((item) => item.callId === event.data.call_id)
        if (tool) {
          tool.status = event.data.status === 'error' ? 'error' : 'complete'
          tool.result = event.data.result
        }
        return
      }
      case 'action_required': {
        const action = event.data.action
        liveActions.value.push(action)
        const tool = liveTools.value.find((item) => item.callId === event.data.call_id)
        if (tool) {
          tool.status = 'awaiting_confirmation'
          tool.action = action
        }
        return
      }
      case 'error': {
        problem.value = {
          code: event.data.code,
          message: event.data.message,
          next: event.data.next,
        }
        return
      }
      case 'turn_end':
        return
    }
  }

  function applyAction(updated: ChatAction) {
    for (const message of messages.value) {
      if (message.action?.id === updated.id) message.action = updated
    }
    const liveIndex = liveActions.value.findIndex((item) => item.id === updated.id)
    if (liveIndex >= 0) liveActions.value[liveIndex] = updated
    for (const tool of liveTools.value) {
      if (tool.action?.id === updated.id) tool.action = updated
    }
  }

  async function loadMatter(matterId: string | null) {
    matterController?.abort()
    matter.value = null
    matterProblem.value = ''
    if (!matterId || !workspace.mattersApi) return
    const controller = new AbortController()
    matterController = controller
    try {
      matter.value = await workspace.mattersApi.read(matterId, controller.signal)
    } catch (cause) {
      if (!isAbort(cause)) matterProblem.value = '无法读取当前事项，助手将使用对话自身上下文。'
    }
  }

  function syntheticMessage(input: {
    id: string
    conversationId: string
    turnId: string
    role: 'user' | 'assistant'
    content: string
    status?: ChatMessage['status']
  }): ChatMessage {
    localSeq += 1
    return {
      id: input.id,
      conversation_id: input.conversationId,
      turn_id: input.turnId,
      seq: 1_000_000_000 + localSeq,
      role: input.role,
      content: input.content,
      tool_calls: [],
      tool_call_id: null,
      tool_name: null,
      status: input.status ?? 'complete',
      error: null,
      created_at: new Date().toISOString(),
      action: null,
    }
  }

  function dispose() {
    streamController?.abort()
    detailController?.abort()
    matterController?.abort()
  }

  return {
    conversations,
    conversation,
    messages,
    liveTools,
    liveActions,
    draft,
    loading,
    loadingDetail,
    sending,
    actionBusy,
    problem,
    matter,
    matterProblem,
    queryMatterId,
    contextMatterId,
    pendingActions,
    unresolvedActions,
    canSend,
    empty,
    initialize,
    loadConversations,
    selectConversation,
    startNewConversation,
    send,
    stop,
    confirmAction,
    rejectAction,
    deleteCurrent,
    dispose,
  }
}

function describe(cause: unknown): AssistantProblem {
  if (cause instanceof AssistantApiError) {
    return { code: cause.code, message: cause.message, next: cause.next }
  }
  if (cause instanceof Error && cause.message) {
    return { code: 'request_failed', message: cause.message }
  }
  return { code: 'request_failed', message: '请求失败，请稍后重试' }
}

function isAbort(cause: unknown): boolean {
  return cause instanceof DOMException && cause.name === 'AbortError'
}
