<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElButton } from 'element-plus'
import AppIcon from '../../shared/ui/AppIcon.vue'
import type { ChatAction } from './contracts'
import AssistantComposer from './AssistantComposer.vue'
import AssistantMessage from './AssistantMessage.vue'
import { formatTime, toolLabel, toolResultSummary } from './presentation'
import { useAssistant, type LiveTool } from './useAssistant'

const assistant = useAssistant()
const {
  conversations,
  conversation,
  messages,
  liveTools,
  draft,
  loading,
  loadingDetail,
  sending,
  actionBusy,
  problem,
  matter,
  matterProblem,
  pendingActions,
  unresolvedActions,
  canSend,
  empty,
  contextMatterId,
  queryMatterId,
} = assistant

const scrollRef = ref<HTMLElement | null>(null)

const contextText = computed(() => {
  if (matter.value) return matter.value.goal
  if (matterProblem.value) return matterProblem.value
  if (contextMatterId.value) return '正在读取事项上下文…'
  return '未绑定事项，可跨事项提问'
})

const suggestions = computed(() =>
  matter.value
    ? ['当前事项有哪些未完成任务？', '查看最新的候选计划', '这个事项有哪些来源？']
    : ['列出我的全部事项', '查看我的个人任务', '我的个人事实库有哪些内容？'],
)

watch(
  () => [messages.value.length, messages.value.at(-1)?.content.length, liveTools.value.length],
  () => {
    void nextTick(() => {
      const element = scrollRef.value
      if (element) element.scrollTop = element.scrollHeight
    })
  },
)

watch(queryMatterId, (next, previous) => {
  if (next && next !== previous) assistant.startNewConversation()
})

onMounted(() => {
  void assistant.initialize().then(() => {
    const element = scrollRef.value
    if (element) element.scrollTop = element.scrollHeight
  })
})
onUnmounted(() => assistant.dispose())

function useSuggestion(text: string) {
  assistant.draft.value = text
}

function handleConfirm(action: ChatAction) {
  void assistant.confirmAction(action)
}

function handleReject(action: ChatAction) {
  void assistant.rejectAction(action)
}

function liveStatus(tool: LiveTool): string {
  if (tool.status === 'running') return '正在执行…'
  if (tool.status === 'awaiting_confirmation') return '等待确认后执行'
  return toolResultSummary(JSON.stringify(tool.result))
}

function dismissProblem() {
  problem.value = null
}
</script>

<template>
  <section class="business-module assistant-page">
    <aside class="assistant-sidebar" aria-label="助手对话">
      <div class="assistant-sidebar-head">
        <div>
          <p class="eyebrow">Pilot</p>
          <h2>Pilot 助手</h2>
        </div>
        <el-button :disabled="sending" @click="assistant.startNewConversation">
          <AppIcon name="plus" :size="16" />
          <span class="new-chat-label">新对话</span>
        </el-button>
      </div>
      <div class="assistant-context" :class="{ empty: !matter && !contextMatterId }">
        <AppIcon name="workbench" :size="16" />
        <div>
          <span>当前事项</span>
          <strong>{{ contextText }}</strong>
        </div>
      </div>
      <div class="conversation-list" role="list">
        <p v-if="loading" class="conversation-hint">正在读取对话…</p>
        <p v-else-if="!conversations.length" class="conversation-hint">还没有对话。</p>
        <button
          v-for="item in conversations"
          :key="item.id"
          type="button"
          class="conversation-item"
          :class="{ active: conversation?.id === item.id }"
          :aria-current="conversation?.id === item.id ? 'true' : undefined"
          :disabled="sending"
          @click="assistant.selectConversation(item.id)"
        >
          <strong>{{ item.title }}</strong>
          <span>{{ formatTime(item.last_message_at ?? item.updated_at) }}</span>
        </button>
      </div>
    </aside>

    <div class="assistant-main">
      <header class="assistant-header">
        <div class="assistant-title">
          <h2>{{ conversation?.title ?? '新对话' }}</h2>
          <p>
            <span>{{ contextText }}</span>
            <span v-if="pendingActions.length" class="pending-note">
              {{ pendingActions.length }} 项待确认
            </span>
          </p>
        </div>
        <el-button
          v-if="conversation"
          text
          :disabled="sending || Boolean(actionBusy)"
          @click="assistant.deleteCurrent"
        >
          删除对话
        </el-button>
      </header>

      <div ref="scrollRef" class="assistant-scroll">
        <div v-if="problem" class="assistant-problem" role="alert">
          <div>
            <strong>{{ problem.message }}</strong>
            <p v-if="problem.next">{{ problem.next }}</p>
            <span v-if="problem.code">{{ problem.code }}</span>
          </div>
          <button type="button" aria-label="关闭错误提示" @click="dismissProblem">
            <AppIcon name="close" :size="16" />
          </button>
        </div>

        <div v-if="loadingDetail" class="assistant-loading">
          <span class="spinner" aria-hidden="true" />正在读取对话…
        </div>

        <div v-else-if="empty" class="assistant-empty">
          <span class="empty-mark" aria-hidden="true"><AppIcon name="sparkle" :size="30" /></span>
          <h3>从当前事项开始提问</h3>
          <p>
            助手可以直接读取事项、任务、来源、候选计划、个人事实与材料。写入类操作会先给出确认卡片，
            确认后才会执行。
          </p>
          <div class="suggestion-list">
            <button
              v-for="suggestion in suggestions"
              :key="suggestion"
              type="button"
              @click="useSuggestion(suggestion)"
            >
              {{ suggestion }}
              <AppIcon name="arrow-right" :size="14" />
            </button>
          </div>
          <p v-if="matterProblem" class="matter-problem">{{ matterProblem }}</p>
        </div>

        <ol v-else class="message-list">
          <AssistantMessage
            v-for="message in messages"
            :key="message.id"
            :message="message"
            :action-busy="actionBusy"
            :streaming="sending"
            @confirm="handleConfirm"
            @reject="handleReject"
          />
          <template v-for="tool in liveTools" :key="`${tool.callId}-${tool.status}`">
            <li v-if="tool.action" class="live-action">
              <AssistantMessage
                :message="{
                  id: tool.action.tool_message_id,
                  conversation_id: tool.action.conversation_id,
                  turn_id: tool.action.tool_message_id,
                  seq: 0,
                  role: 'tool',
                  content: '',
                  tool_calls: [],
                  tool_call_id: tool.callId,
                  tool_name: tool.toolName,
                  status: 'awaiting_confirmation',
                  error: null,
                  created_at: tool.action.created_at,
                  action: tool.action,
                }"
                :action-busy="actionBusy"
                @confirm="handleConfirm"
                @reject="handleReject"
              />
            </li>
            <li v-else class="assistant-tool live" :class="{ failed: tool.status === 'error' }">
              <span class="tool-mark" aria-hidden="true">
                <AppIcon :name="tool.status === 'error' ? 'alert' : 'refresh'" :size="14" />
              </span>
              <div class="tool-text">
                <strong>{{ toolLabel(tool.toolName) }}</strong>
                <span>{{ liveStatus(tool) }}</span>
              </div>
            </li>
          </template>
        </ol>
      </div>

      <AssistantComposer
        v-model="draft"
        :can-send="canSend"
        :sending="sending"
        :blocked="unresolvedActions.length > 0"
        @send="assistant.send"
        @stop="assistant.stop"
      />
    </div>
  </section>
</template>

<style scoped>
.assistant-page {
  display: grid;
  grid-template-columns: 272px minmax(0, 1fr);
  height: 100dvh;
  min-height: 560px;
  overflow: hidden;
  background: var(--page2-bg);
}
.assistant-sidebar {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: var(--space-4);
  padding: var(--space-6) var(--space-4);
  border-right: 1px solid var(--page2-line);
  background: var(--surface);
  overflow: hidden;
}
.assistant-sidebar-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
}
.assistant-sidebar-head h2 {
  margin: 2px 0 0;
  font-size: var(--text-section);
}
.eyebrow {
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-micro);
  letter-spacing: 0.12em;
  text-transform: uppercase;
}
.assistant-sidebar-head .el-button {
  flex: 0 0 auto;
  min-height: 38px;
  margin: 0;
}
.new-chat-label {
  margin-left: 4px;
}
.assistant-context {
  display: flex;
  gap: 9px;
  align-items: flex-start;
  padding: 10px 12px;
  border: 1px solid var(--review-line);
  border-radius: var(--radius-panel);
  background: var(--page2-lavender);
  color: var(--page2-brand);
}
.assistant-context.empty {
  border-style: dashed;
  border-color: var(--page2-line);
  background: var(--surface-muted);
  color: var(--page2-muted);
}
.assistant-context svg {
  flex: 0 0 auto;
  margin-top: 2px;
}
.assistant-context div {
  display: grid;
  gap: 2px;
  min-width: 0;
}
.assistant-context span {
  font-size: var(--text-micro);
}
.assistant-context strong {
  font-size: var(--text-small);
  font-weight: 600;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.conversation-list {
  display: grid;
  gap: 4px;
  min-height: 0;
  overflow-y: auto;
}
.conversation-hint {
  margin: 0;
  padding: 6px 4px;
  color: var(--page2-muted);
  font-size: var(--text-small);
}
.conversation-item {
  display: grid;
  gap: 2px;
  width: 100%;
  padding: 9px 10px;
  border: 1px solid transparent;
  border-radius: var(--radius-control);
  background: transparent;
  color: var(--page2-ink);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.conversation-item:hover {
  background: var(--surface-muted);
}
.conversation-item.active {
  border-color: var(--page2-line);
  background: var(--page2-lavender);
  color: var(--page2-brand);
}
.conversation-item strong {
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: var(--text-small);
  font-weight: 600;
  white-space: nowrap;
}
.conversation-item span {
  color: var(--page2-muted);
  font-size: var(--text-micro);
}
.assistant-main {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
}
.assistant-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-5) var(--space-6) var(--space-4);
  border-bottom: 1px solid var(--page2-line);
  background: var(--page2-bg);
}
.assistant-title {
  min-width: 0;
}
.assistant-title h2 {
  margin: 0 0 3px;
  font-size: var(--text-section);
}
.assistant-title p {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
}
.pending-note {
  padding: 2px 8px;
  border-radius: var(--radius-pill);
  background: var(--page2-lavender);
  color: var(--page2-brand);
}
.assistant-header .el-button {
  flex: 0 0 auto;
  margin: 0;
}
.assistant-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--space-5) var(--space-6) var(--space-6);
}
.assistant-problem {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
  padding: 10px 12px;
  border: 1px solid var(--danger-ink);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: var(--danger-ink);
}
.assistant-problem div {
  display: grid;
  gap: 3px;
  min-width: 0;
}
.assistant-problem strong {
  font-size: var(--text-small);
}
.assistant-problem p {
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
}
.assistant-problem span {
  color: var(--page2-muted);
  font-size: var(--text-micro);
}
.assistant-problem button {
  flex: 0 0 auto;
  padding: 2px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.assistant-loading {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: center;
  padding: 40px 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
}
.spinner {
  width: 14px;
  height: 14px;
  border: 2px solid var(--page2-line);
  border-top-color: var(--page2-brand);
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}
@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
.assistant-empty {
  width: min(100%, 560px);
  margin: 6vh auto 0;
  text-align: center;
}
.empty-mark {
  display: inline-grid;
  width: 58px;
  height: 58px;
  place-items: center;
  border: 1px solid var(--review-line);
  border-radius: 18px;
  background: var(--page2-lavender);
  color: var(--page2-brand);
}
.assistant-empty h3 {
  margin: var(--space-4) 0 var(--space-2);
  font-size: var(--text-section);
}
.assistant-empty > p {
  margin: 0 0 var(--space-5);
  color: var(--page2-muted);
  line-height: 1.6;
}
.suggestion-list {
  display: grid;
  gap: 8px;
}
.suggestion-list button {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  padding: 11px 14px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: var(--page2-ink);
  font: inherit;
  font-size: var(--text-label);
  text-align: left;
  cursor: pointer;
}
.suggestion-list button:hover {
  border-color: var(--review-line);
  background: var(--page2-lavender);
}
.suggestion-list svg {
  flex: 0 0 auto;
  color: var(--page2-brand);
}
.matter-problem {
  margin-top: var(--space-4);
  color: var(--danger-ink);
  font-size: var(--text-small);
}
.message-list {
  display: grid;
  gap: 12px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.live-action {
  list-style: none;
}
.assistant-tool {
  display: flex;
  gap: 9px;
  align-items: flex-start;
  margin-left: 40px;
  padding: 7px 10px;
  border: 1px dashed var(--page2-line);
  border-radius: var(--radius-control);
  color: var(--page2-muted);
  font-size: var(--text-small);
  list-style: none;
}
.assistant-tool.failed {
  border-color: var(--danger-ink);
  color: var(--danger-ink);
}
.tool-mark {
  display: grid;
  flex: 0 0 20px;
  width: 20px;
  height: 20px;
  place-items: center;
  border-radius: 50%;
  background: var(--surface-muted);
}
.tool-text {
  display: grid;
  gap: 1px;
  min-width: 0;
}
.tool-text strong {
  color: var(--page2-ink);
  font-weight: 600;
}
.tool-text span {
  overflow-wrap: anywhere;
}
@media (max-width: 900px) {
  .assistant-page {
    grid-template-columns: 1fr;
    grid-template-rows: auto minmax(0, 1fr);
    height: calc(100dvh - 92px);
  }
  .assistant-sidebar {
    flex-direction: row;
    align-items: center;
    gap: 10px;
    padding: 10px var(--space-3);
    border-right: 0;
    border-bottom: 1px solid var(--page2-line);
    overflow-x: auto;
  }
  .assistant-sidebar-head {
    flex: 0 0 auto;
    align-items: center;
  }
  .assistant-sidebar-head h2 {
    font-size: var(--text-label);
  }
  .eyebrow,
  .assistant-context,
  .conversation-hint {
    display: none;
  }
  .assistant-sidebar-head .el-button {
    min-height: 34px;
  }
  .new-chat-label {
    display: none;
  }
  .conversation-list {
    display: flex;
    gap: 6px;
    overflow-x: auto;
    overflow-y: hidden;
  }
  .conversation-item {
    width: auto;
    max-width: 180px;
    flex: 0 0 auto;
    padding: 6px 10px;
  }
  .conversation-item span {
    display: none;
  }
  .assistant-header {
    padding: var(--space-3) var(--space-4);
  }
  .assistant-scroll {
    padding: var(--space-3) var(--space-3) var(--space-4);
  }
  .assistant-empty {
    margin-top: 3vh;
  }
}
</style>
