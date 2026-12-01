<script setup lang="ts">
import { computed } from 'vue'
import { isCustomFactKey } from './contracts'

const props = defineProps<{ fields: string[]; label: string }>()

const customFields = computed(() => [...new Set(props.fields.filter(isCustomFactKey))])
</script>

<template>
  <div v-if="customFields.length" class="missing-fact-actions">
    <span class="muted">事实库未登记此条件：</span>
    <RouterLink
      v-for="factKey in customFields"
      :key="factKey"
      class="el-button el-button--small"
      :to="{ name: 'facts', query: { category: 'other', fact_key: factKey, title: label } }"
      >补充「{{ factKey }}」</RouterLink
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
