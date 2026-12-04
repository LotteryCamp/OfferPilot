<script setup lang="ts">
import { useTheme, type ThemePreference } from '../../app/theme'
import SettingsRow from './SettingsRow.vue'
import SettingsSection from './SettingsSection.vue'
import SettingsView from './SettingsView.vue'

const { preference, resolved, setThemePreference } = useTheme()
const themeOptions: { value: ThemePreference; label: string }[] = [
  { value: 'system', label: '跟随系统' },
  { value: 'light', label: '浅色' },
  { value: 'dark', label: '深色' },
]
</script>

<template>
  <SettingsView title="外观" description="选择应用中显示的颜色。">
    <SettingsSection title="视觉风格">
      <SettingsRow title="颜色模式" description="使用浅色或深色模式，或跟随系统设置。">
        <div class="appearance-options" role="group" aria-label="颜色模式">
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
      </SettingsRow>
      <SettingsRow title="当前显示" description="跟随系统时由操作系统的深浅色设置决定。">
        <span class="appearance-current" aria-live="polite">{{
          resolved === 'dark' ? '深色' : '浅色'
        }}</span>
      </SettingsRow>
    </SettingsSection>
  </SettingsView>
</template>

<style scoped>
.appearance-options {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
  padding: 4px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface-muted);
}

.appearance-option {
  min-height: 32px;
  padding: 4px 16px;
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
  color: var(--page2-ink);
  font-size: var(--text-label);
}
</style>
