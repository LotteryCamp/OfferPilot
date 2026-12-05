<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '../../shared/ui/AppIcon.vue'
import AssistantActionCard from './AssistantActionCard.vue'
import type { ChatAction, ChatMessage } from './contracts'
import { renderMarkdown } from './markdown'
import { toolLabel, toolResultSummary } from './presentation'

const props = defineProps<{
  message: ChatMessage
  actionBusy: string | null
  streaming?: boolean
}>()
const emit = defineEmits<{
  confirm: [action: ChatAction]
  reject: [action: ChatAction]
}>()

const isUser = computed(() => props.message.role === 'user')
const isAssistant = computed(() => props.message.role === 'assistant')
const isTool = computed(() => props.message.role === 'tool')
const hasText = computed(() => props.message.content.trim().length > 0)
const rendered = computed(() =>
  isAssistant.value && hasText.value ? renderMarkdown(props.message.content) : '',
)
const toolSummary = computed(() => (isTool.value ? toolResultSummary(props.message.content) : ''))
const toolError = computed(() => {
  if (!isTool.value) return null
  try {
    const parsed = JSON.parse(props.message.content) as { error?: { message?: unknown } }
    const message = parsed.error?.message
    return typeof message === 'string' ? message : null
  } catch {
    return null
  }
})
const toolFailed = computed(
  () =>
    isTool.value &&
    (props.message.status === 'failed' || Boolean(toolError.value)) &&
    !props.message.action,
)
const messageError = computed(() => {
  const error = props.message.error
  if (!error) return null
  const message = error.message
  return typeof message === 'string' ? message : null
})
</script>

<template>
  <template v-if="isUser">
    <li class="assistant-message user">
      <div class="user-bubble">{{ message.content }}</div>
    </li>
  </template>
  <template
    v-else-if="
      isAssistant && (hasText || message.status === 'running' || message.status === 'failed')
    "
  >
    <li class="assistant-message assistant">
      <span class="assistant-avatar" aria-hidden="true"><AppIcon name="sparkle" :size="16" /></span>
      <div class="assistant-bubble">
        <!-- 渲染结果已由 DOMPurify 按白名单清洗。 -->
        <!-- eslint-disable-next-line vue/no-v-html -->
        <div v-if="hasText" class="markdown-body" v-html="rendered" />
        <span
          v-else-if="message.status === 'running' && streaming"
          class="typing"
          aria-label="正在回复"
          ><i /><i /><i
        /></span>
        <p v-else-if="message.status === 'running'" class="message-error">回复尚未结束。</p>
        <p v-if="message.status === 'failed'" class="message-error">
          {{ messageError ?? '这条回复未完成。' }}
        </p>
      </div>
    </li>
  </template>
  <template v-else-if="isTool && message.action">
    <li class="assistant-message action">
      <AssistantActionCard
        :action="message.action"
        :busy="actionBusy"
        @confirm="emit('confirm', $event)"
        @reject="emit('reject', $event)"
      />
    </li>
  </template>
  <template v-else-if="isTool">
    <li class="assistant-tool" :class="{ failed: toolFailed }">
      <span class="tool-mark" aria-hidden="true">
        <AppIcon :name="toolFailed ? 'alert' : 'check'" :size="14" />
      </span>
      <div class="tool-text">
        <strong>{{ toolLabel(message.tool_name ?? '') }}</strong>
        <span>{{ toolError ?? toolSummary }}</span>
      </div>
    </li>
  </template>
</template>

<style scoped>
.assistant-message {
  display: flex;
  gap: 10px;
  margin: 0;
  list-style: none;
}
.assistant-message.user {
  justify-content: flex-end;
}
.user-bubble {
  max-width: min(680px, 82%);
  padding: 11px 14px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
  border-bottom-right-radius: var(--radius-control);
  background: var(--page2-brand);
  color: #fff;
  font-size: var(--text-body);
  line-height: 1.6;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.assistant-message.assistant {
  align-items: flex-start;
}
.assistant-avatar {
  display: grid;
  flex: 0 0 30px;
  width: 30px;
  height: 30px;
  place-items: center;
  border-radius: var(--radius-control);
  background: var(--page2-lavender);
  color: var(--page2-brand);
}
.assistant-bubble {
  min-width: 0;
  max-width: min(760px, 88%);
  padding: 11px 14px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
  border-top-left-radius: var(--radius-control);
  background: var(--surface);
  font-size: var(--text-body);
  line-height: 1.65;
}
.assistant-message.action {
  display: block;
}
.assistant-message.action :deep(.assistant-action) {
  max-width: 620px;
}
.typing {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  padding: 4px 0;
}
.typing i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--page2-muted);
  animation: typing 1s ease-in-out infinite;
}
.typing i:nth-child(2) {
  animation-delay: 0.15s;
}
.typing i:nth-child(3) {
  animation-delay: 0.3s;
}
@keyframes typing {
  0%,
  100% {
    opacity: 0.35;
    transform: translateY(0);
  }
  50% {
    opacity: 1;
    transform: translateY(-2px);
  }
}
.message-error {
  margin: 8px 0 0;
  color: var(--danger-ink);
  font-size: var(--text-small);
}
.assistant-tool {
  display: flex;
  gap: 9px;
  align-items: flex-start;
  margin: 0 0 0 40px;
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
:deep(.markdown-body) {
  overflow-wrap: anywhere;
}
:deep(.markdown-body > :first-child) {
  margin-top: 0;
}
:deep(.markdown-body > :last-child) {
  margin-bottom: 0;
}
:deep(.markdown-body p) {
  margin: 0 0 8px;
}
:deep(.markdown-body ul),
:deep(.markdown-body ol) {
  margin: 0 0 8px;
  padding-left: 20px;
}
:deep(.markdown-body code) {
  padding: 1px 5px;
  border-radius: 5px;
  background: var(--surface-muted);
  font-size: 0.9em;
}
:deep(.markdown-body pre) {
  overflow-x: auto;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  background: var(--surface-muted);
}
:deep(.markdown-body pre code) {
  padding: 0;
  background: none;
}
:deep(.markdown-body a) {
  color: var(--page2-brand);
  text-decoration: underline;
}
:deep(.markdown-body table) {
  width: 100%;
  margin: 0 0 8px;
  border-collapse: collapse;
  font-size: var(--text-small);
}
:deep(.markdown-body th),
:deep(.markdown-body td) {
  padding: 5px 8px;
  border: 1px solid var(--page2-line);
  text-align: left;
}
:deep(.markdown-body blockquote) {
  margin: 0 0 8px;
  padding-left: 12px;
  border-left: 3px solid var(--review-line);
  color: var(--page2-muted);
}
</style>
