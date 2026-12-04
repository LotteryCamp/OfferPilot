<script setup lang="ts">
defineProps<{
  title: string
  description?: string
}>()
</script>

<template>
  <section class="settings-view business-module">
    <header class="settings-view-head">
      <div class="settings-view-title">
        <h1>{{ title }}</h1>
        <p v-if="description">{{ description }}</p>
      </div>
      <div v-if="$slots.actions" class="settings-view-actions">
        <slot name="actions" />
      </div>
    </header>
    <slot />
  </section>
</template>

<style scoped>
.settings-view {
  display: grid;
  gap: var(--space-6);
  min-width: 0;
}

.settings-view-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3) var(--space-6);
}

.settings-view-title {
  min-width: 0;
}

.settings-view-title h1 {
  margin: 0;
}

.settings-view-title p {
  max-width: 72ch;
  margin: 8px 0 0;
  color: var(--page2-muted);
  font-size: var(--text-body);
  line-height: 1.6;
}

.settings-view-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
</style>
