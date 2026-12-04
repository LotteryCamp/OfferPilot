<script setup lang="ts">
import { computed } from 'vue'
import { ElButton } from 'element-plus'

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

function onKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return
  event.preventDefault()
  if (props.canSend) emit('send')
}
</script>

<template>
  <form class="assistant-composer" @submit.prevent="canSend && emit('send')">
    <el-input
      :model-value="modelValue"
      type="textarea"
      :rows="3"
      maxlength="20000"
      show-word-limit
      resize="none"
      :placeholder="placeholder"
      :disabled="sending"
      @update:model-value="emit('update:modelValue', $event)"
      @keydown="onKeydown"
    />
    <div class="composer-actions">
      <span class="composer-hint">Enter 发送，Shift + Enter 换行</span>
      <el-button v-if="sending" @click="emit('stop')">停止</el-button>
      <el-button v-else type="primary" native-type="submit" :disabled="!canSend"> 发送 </el-button>
    </div>
  </form>
</template>

<style scoped>
.assistant-composer {
  display: grid;
  gap: 8px;
  padding: 12px var(--space-5) var(--space-4);
  border-top: 1px solid var(--page2-line);
  background: var(--page2-bg);
}
.assistant-composer :deep(.el-textarea__inner) {
  min-height: 76px !important;
  padding: 10px 12px;
  border-radius: var(--radius-panel);
  background: var(--surface);
  font-family: inherit;
  font-size: var(--text-label);
  line-height: 1.6;
}
.composer-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.composer-hint {
  color: var(--page2-muted);
  font-size: var(--text-micro);
}
.composer-actions .el-button {
  min-height: 36px;
  margin: 0;
}
@media (max-width: 700px) {
  .assistant-composer {
    padding-inline: var(--space-3);
  }
  .composer-hint {
    display: none;
  }
  .composer-actions {
    justify-content: flex-end;
  }
}
</style>
