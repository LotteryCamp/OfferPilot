<script setup lang="ts">
defineProps<{
  title: string
  description?: string
}>()
</script>

<template>
  <div class="settings-row">
    <div class="settings-row-text">
      <h3>{{ title }}</h3>
      <p v-if="description">{{ description }}</p>
    </div>
    <div class="settings-row-control">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.settings-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-3) var(--space-6);
  padding-block: var(--space-4);
  border-top: 1px solid var(--page2-line);
}

.settings-row-text {
  display: grid;
  min-width: 0;
  gap: 2px;
}

.settings-row-text h3 {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
}

.settings-row-text p {
  max-width: 56ch;
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.5;
}

.settings-row-control {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
  min-width: 0;
}

@media (max-width: 720px) {
  .settings-row {
    grid-template-columns: minmax(0, 1fr);
    align-items: start;
  }

  .settings-row-control {
    justify-content: flex-start;
  }
}
</style>
