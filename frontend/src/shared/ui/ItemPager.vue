<script setup lang="ts">
import { ElButton } from 'element-plus'
import AppIcon from './AppIcon.vue'

defineProps<{ total: number; label: string }>()
const index = defineModel<number>({ required: true })
</script>

<template>
  <nav v-if="total" class="item-pager" :aria-label="label">
    <ElButton :disabled="index === 0" @click="index -= 1">
      <AppIcon name="chevron-left" :size="18" />
      上一个
    </ElButton>
    <span class="item-position" role="status">第 {{ index + 1 }} / {{ total }} 项</span>
    <ElButton :disabled="index >= total - 1" @click="index += 1">
      下一个
      <AppIcon name="chevron-right" :size="18" />
    </ElButton>
  </nav>
</template>

<style scoped>
.item-pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: clamp(6px, 2vw, 18px);
  padding-block: var(--space-2);
}

.item-pager .el-button {
  min-height: 44px;
  margin: 0;
  padding-inline: clamp(8px, 2vw, 16px);
  font-size: 0.9375rem;
}

.item-pager .el-button :deep(span) {
  gap: 6px;
}

.item-position {
  color: var(--page2-muted);
  font-size: 0.9375rem;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
</style>
