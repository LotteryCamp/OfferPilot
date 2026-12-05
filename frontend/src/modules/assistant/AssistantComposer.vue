<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from '../../shared/ui/AppIcon.vue'

const MAX_LENGTH = 20000

const props = defineProps<{
  modelValue: string
  canSend: boolean
  sending: boolean
  blocked: boolean
}>()
const emit = defineEmits<{
  'update:modelValue': [value: string]
  send: []
  stop: []
}>()

const placeholder = computed(() => {
  if (props.sending) return '正在回复…'
  if (props.blocked) return '请先处理上方的待确认操作。'
  return '询问当前事项的任务、来源、计划或材料…'
})

const nearLimit = computed(() => props.modelValue.length >= MAX_LENGTH - 2000)

function onKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return
  event.preventDefault()
  if (props.canSend) emit('send')
}
</script>

<template>
  <form class="assistant-composer" @submit.prevent="canSend && emit('send')">
    <div class="composer-surface">
      <el-input
        class="composer-input"
        :model-value="modelValue"
        type="textarea"
        :autosize="{ minRows: 1, maxRows: 6 }"
        :maxlength="MAX_LENGTH"
        resize="none"
        :placeholder="placeholder"
        :disabled="sending"
        aria-label="消息内容"
        @update:model-value="emit('update:modelValue', $event)"
        @keydown="onKeydown"
      />
      <div class="composer-actions">
        <span class="composer-hint">Enter 发送，Shift + Enter 换行</span>
        <div class="composer-tools">
          <span v-if="nearLimit" class="composer-count" role="status" aria-live="polite">
            {{ modelValue.length }} / {{ MAX_LENGTH }}
          </span>
          <button
            v-if="sending"
            type="button"
            class="composer-send is-stop"
            aria-label="停止生成"
            title="停止生成"
            @click="emit('stop')"
          >
            <AppIcon name="stop" :size="16" />
          </button>
          <button
            v-else
            type="submit"
            class="composer-send"
            aria-label="发送消息"
            :disabled="!canSend"
          >
            <AppIcon name="arrow-up" :size="18" />
          </button>
        </div>
      </div>
    </div>
  </form>
</template>

<style scoped>
.assistant-composer {
  padding: var(--space-4) var(--space-6) var(--space-5);
  background: var(--page2-bg);
}

.composer-surface {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-3) var(--space-2);
  border: 1px solid var(--page2-line);
  border-radius: 20px;
  background: var(--surface);
  box-shadow: 0 1px 2px rgb(0 0 0 / 6%);
  transition:
    border-color var(--motion-fast) var(--ease-out),
    box-shadow var(--motion-fast) var(--ease-out);
}

.composer-surface:focus-within {
  border-color: var(--page2-brand);
  box-shadow: 0 0 0 3px var(--page2-lavender);
}

.composer-input :deep(.el-textarea__inner) {
  padding: 2px 4px;
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  color: var(--page2-ink);
  font-family: inherit;
  font-size: var(--text-body);
  line-height: 1.6;
}

.composer-input :deep(.el-textarea__inner:focus) {
  box-shadow: none;
}

.composer-input :deep(.el-textarea__inner::placeholder) {
  color: var(--page2-muted);
}

.composer-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding-left: 4px;
}

.composer-hint {
  color: var(--page2-muted);
  font-size: var(--text-micro);
}

.composer-tools {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin-left: auto;
}

.composer-count {
  color: var(--page2-muted);
  font-size: var(--text-micro);
  font-variant-numeric: tabular-nums;
}

.composer-send {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: var(--page2-brand);
  color: var(--brand-contrast);
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--ease-out),
    color var(--motion-fast) var(--ease-out),
    opacity var(--motion-fast) var(--ease-out);
}

.composer-send:hover:not(:disabled) {
  background: var(--brand-hover);
}

.composer-send:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 2px;
}

.composer-send:disabled {
  background: var(--surface-muted);
  color: var(--page2-muted);
  cursor: not-allowed;
}

.composer-send.is-stop {
  background: var(--page2-ink);
  color: var(--page2-bg);
}

.composer-send.is-stop:hover {
  opacity: 0.85;
}

@media (max-width: 700px) {
  .assistant-composer {
    padding-inline: var(--space-3);
  }

  .composer-hint {
    display: none;
  }
}
</style>
