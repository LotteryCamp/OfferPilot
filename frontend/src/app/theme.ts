import { computed, ref } from 'vue'

export type ThemePreference = 'system' | 'light' | 'dark'
export type ResolvedTheme = 'light' | 'dark'

const STORAGE_KEY = 'offerpilot-theme'
const darkQuery = window.matchMedia('(prefers-color-scheme: dark)')

function readPreference(): ThemePreference {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY)
    if (stored === 'light' || stored === 'dark' || stored === 'system') return stored
  } catch {
    // Storage can be unavailable; fall back to following the system.
  }
  return 'system'
}

const preference = ref<ThemePreference>(readPreference())
const systemPrefersDark = ref(darkQuery.matches)
const resolved = computed<ResolvedTheme>(() =>
  preference.value === 'system' ? (systemPrefersDark.value ? 'dark' : 'light') : preference.value,
)

function applyTheme() {
  const dark = resolved.value === 'dark'
  document.documentElement.classList.toggle('dark', dark)
  document.documentElement.style.colorScheme = dark ? 'dark' : 'light'
}

darkQuery.addEventListener('change', (event) => {
  systemPrefersDark.value = event.matches
  if (preference.value === 'system') applyTheme()
})

export function setThemePreference(next: ThemePreference) {
  preference.value = next
  try {
    window.localStorage.setItem(STORAGE_KEY, next)
  } catch {
    // The preference still applies to the current page when storage is unavailable.
  }
  applyTheme()
}

export function useTheme() {
  return { preference, resolved, setThemePreference }
}

applyTheme()
