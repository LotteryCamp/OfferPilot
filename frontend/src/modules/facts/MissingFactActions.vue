<script setup lang="ts">
import { computed } from 'vue'
import { isCustomFactKey } from './contracts'

const props = defineProps<{ fields: string[]; label: string }>()

const customFields = computed(() => [
  ...new Set(props.fields.filter((field) => field && isCustomFactKey(field))),
])

function supplementHref(factKey: string) {
  const params = new URLSearchParams({
    category: 'other',
    fact_key: factKey,
    title: props.label,
  })
  return `/facts?${params.toString()}`
}
</script>

<template>
  <div v-if="customFields.length" class="missing-fact-actions">
    <span class="muted">事实库未登记此条件：</span>
    <a
      v-for="factKey in customFields"
      :key="factKey"
      class="el-button el-button--small"
      :href="supplementHref(factKey)"
      >补充「{{ factKey }}」</a
    >
  </div>
</template>

<style scoped>
.missing-fact-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}
.missing-fact-actions a {
  text-decoration: none;
}
</style>
