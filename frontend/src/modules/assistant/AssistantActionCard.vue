<script setup lang="ts">
import { computed } from 'vue'
import { ElButton } from 'element-plus'
import AppIcon from '../../shared/ui/AppIcon.vue'
import type { ChatAction, ChatActionStatus } from './contracts'
import { actionError, actionFields, actionResultSummary, toolLabel } from './presentation'

const props = defineProps<{
  action: ChatAction
  busy: string | null
}>()
const emit = defineEmits<{
  confirm: [action: ChatAction]
  reject: [action: ChatAction]
}>()

const statusLabels: Record<ChatActionStatus, string> = {
  pending: '待确认',
  executing: '执行中',
  succeeded: '已完成',
  failed: '失败',
  rejected: '已拒绝',
}

const label = computed(() => toolLabel(props.action.tool_name))
const fields = computed(() => actionFields(props.action))
const error = computed(() => actionError(props.action.error))
const result = computed(() => actionResultSummary(props.action))
const pending = computed(() => props.action.status === 'pending')
const disabled = computed(() => props.busy !== null)
</script>

<template>
  <section class="assistant-action" :class="`status-${action.status}`" :aria-label="label">
    <header class="action-head">
      <span class="action-icon" aria-hidden="true"><AppIcon name="sparkle" :size="18" /></span>
      <div class="action-title">
        <p>{{ label }}</p>
        <strong>{{ action.summary }}</strong>
      </div>
      <span class="action-status">{{ statusLabels[action.status] }}</span>
    </header>
    <dl v-if="fields.length" class="action-fields">
      <div v-for="field in fields" :key="field.label" class="action-field">
        <dt>{{ field.label }}</dt>
        <dd>{{ field.value }}</dd>
      </div>
    </dl>
    <p v-if="action.status === 'succeeded' && result" class="action-result">
      <AppIcon name="check" :size="16" />{{ result }}
    </p>
    <p v-else-if="action.status === 'rejected'" class="action-result muted">该操作不会执行。</p>
    <p v-else-if="action.status === 'failed'" class="action-result failed">
      <AppIcon name="alert" :size="16" />{{ error ?? '执行失败' }}
    </p>
    <p v-else-if="action.status === 'executing'" class="action-result muted">
      <span class="spinner" aria-hidden="true" />正在执行，请稍候…
    </p>
    <div v-if="pending" class="action-buttons">
      <el-button
        type="primary"
        :disabled="disabled"
        :loading="busy === action.id"
        @click="emit('confirm', action)"
      >
        确认执行
      </el-button>
      <el-button :disabled="disabled" @click="emit('reject', action)">拒绝</el-button>
    </div>
  </section>
</template>

<style scoped>
.assistant-action {
  display: grid;
  gap: 12px;
  padding: 16px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
  background: var(--surface);
  box-shadow: var(--shadow-raised);
}
.assistant-action.status-pending {
  border-color: var(--review-line);
  background: var(--page2-lavender);
}
.action-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.action-icon {
  display: grid;
  flex: 0 0 32px;
  width: 32px;
  height: 32px;
  place-items: center;
  border-radius: var(--radius-control);
  background: var(--page2-lavender);
  color: var(--page2-brand);
}
.action-title {
  flex: 1;
  min-width: 0;
}
.action-title p {
  margin: 0 0 2px;
  color: var(--page2-muted);
  font-size: var(--text-small);
}
.action-title strong {
  display: block;
  overflow-wrap: anywhere;
  font-size: var(--text-label);
  line-height: 1.5;
}
.action-status {
  flex: 0 0 auto;
  padding: 3px 9px;
  border-radius: var(--radius-pill);
  background: var(--surface-muted);
  color: var(--page2-muted);
  font-size: var(--text-micro);
  white-space: nowrap;
}
.status-pending .action-status {
  background: var(--page2-brand);
  color: #fff;
}
.status-succeeded .action-status {
  background: var(--surface-muted);
  color: var(--success-ink);
}
.status-failed .action-status {
  background: var(--surface-muted);
  color: var(--danger-ink);
}
.action-fields {
  display: grid;
  gap: 6px;
  margin: 0;
  padding: 10px 0 0;
  border-top: 1px solid var(--page2-line);
}
.action-field {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 10px;
  font-size: var(--text-small);
}
.action-field dt {
  color: var(--page2-muted);
}
.action-field dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.action-result {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin: 0;
  font-size: var(--text-small);
  line-height: 1.5;
}
.action-result svg {
  flex: 0 0 auto;
  margin-top: 2px;
}
.action-result.failed {
  color: var(--danger-ink);
}
.action-result.muted {
  color: var(--page2-muted);
}
.action-buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.action-buttons .el-button {
  min-height: 38px;
  margin: 0;
}
.spinner {
  width: 12px;
  height: 12px;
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
</style>
