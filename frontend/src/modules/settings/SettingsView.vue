<script setup lang="ts">
defineProps<{
  title: string
  description?: string
}>()
</script>

<template>
  <section class="settings-view">
    <header class="settings-view-head">
      <h1>{{ title }}</h1>
      <p v-if="description">{{ description }}</p>
    </header>
    <slot />
  </section>
</template>

<style scoped>
.settings-view {
  display: grid;
  gap: var(--space-5);
  min-width: 0;
}

.settings-view-head h1 {
  margin: 0;
}

.settings-view-head p {
  max-width: 72ch;
  margin: 6px 0 0;
  color: var(--page2-muted);
  font-size: var(--text-label);
}
</style>
