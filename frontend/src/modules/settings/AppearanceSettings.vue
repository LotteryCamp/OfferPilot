<script setup lang="ts">
import { useTheme, type ThemePreference } from '../../app/theme'
import SettingsView from './SettingsView.vue'

const { preference, resolved, setThemePreference } = useTheme()
const themeOptions: { value: ThemePreference; label: string }[] = [
  { value: 'system', label: '跟随系统' },
  { value: 'light', label: '浅色' },
  { value: 'dark', label: '深色' },
]
</script>

<template>
  <SettingsView title="外观">
    <section class="card account-appearance" aria-labelledby="appearance-title">
      <h2 id="appearance-title">界面配色</h2>
      <p class="appearance-copy">选择界面配色。跟随系统会随操作系统的深浅色设置自动切换。</p>
      <div class="appearance-options" role="group" aria-label="外观主题">
        <button
          v-for="option in themeOptions"
          :key="option.value"
          type="button"
          class="appearance-option"
          :class="{ 'is-active': preference === option.value }"
          :aria-pressed="preference === option.value"
          @click="setThemePreference(option.value)"
        >
          {{ option.label }}
        </button>
      </div>
      <p class="appearance-current" aria-live="polite">
        当前显示：{{ resolved === 'dark' ? '深色' : '浅色' }}
      </p>
    </section>
  </SettingsView>
</template>

<style scoped>
.account-appearance {
  display: grid;
  gap: var(--space-3);
}

.account-appearance h2 {
  margin: 0;
}

.appearance-copy {
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-label);
}

.appearance-options {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  width: fit-content;
  padding: 4px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface-muted);
}

.appearance-option {
  min-height: 36px;
  padding: 6px 16px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--page2-muted);
  font: inherit;
  font-size: var(--text-label);
  font-weight: 600;
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--ease-out),
    color var(--motion-fast) var(--ease-out);
}

.appearance-option:hover {
  color: var(--page2-ink);
}

.appearance-option.is-active {
  background: var(--surface);
  color: var(--page2-brand);
  box-shadow: 0 1px 2px rgb(35 32 49 / 12%);
}

.appearance-current {
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
}
</style>
