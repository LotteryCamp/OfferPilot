<script setup lang="ts">
defineProps<{
  title: string
  description?: string
}>()
</script>

<template>
  <section class="settings-section">
    <header class="settings-section-head">
      <div class="settings-section-title">
        <h2>{{ title }}</h2>
        <p v-if="description">{{ description }}</p>
      </div>
      <div v-if="$slots.actions" class="settings-section-actions">
        <slot name="actions" />
      </div>
    </header>
    <div class="settings-rows">
      <slot />
    </div>
  </section>
</template>

<style scoped>
.settings-section {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
}

.settings-section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2) var(--space-4);
}

.settings-section-title {
  min-width: 0;
}

.settings-section-title h2 {
  margin: 0;
  font-size: 1rem;
  font-weight: 600;
}

.settings-section-title p {
  margin: 4px 0 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.5;
}

.settings-section-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}

.settings-rows {
  display: grid;
  min-width: 0;
}
</style>
