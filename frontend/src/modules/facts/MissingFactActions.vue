<script setup lang="ts">
import { computed } from 'vue'
import { isCustomFactKey } from './contracts'

const props = defineProps<{ fields: string[]; label: string; names?: Record<string, string> }>()

const customFields = computed(() => [...new Set(props.fields.filter(isCustomFactKey))])
function nameFor(field: string) {
  return props.names?.[field] ?? '本条要求中的相关信息'
}
</script>

<template>
  <div v-if="customFields.length" class="missing-fact-actions">
    <RouterLink
      v-for="factKey in customFields"
      :key="factKey"
      class="el-button el-button--small"
      :to="{
        name: 'facts',
        query: {
          category: 'other',
          fact_key: factKey,
          title: nameFor(factKey) === '本条要求中的相关信息' ? label : nameFor(factKey),
        },
      }"
      >补充「{{ nameFor(factKey) }}」</RouterLink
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
