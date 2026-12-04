<script setup lang="ts">
withDefaults(
  defineProps<{
    name:
      | 'workbench'
      | 'calendar'
      | 'archive'
      | 'user'
      | 'sun'
      | 'shield'
      | 'sparkle'
      | 'info'
      | 'alert'
      | 'plus'
      | 'arrow-right'
      | 'refresh'
      | 'external'
      | 'check'
      | 'clock'
      | 'file'
      | 'search'
      | 'chevron-right'
      | 'chevron-left'
      | 'chevron-down'
      | 'pencil'
      | 'more'
      | 'logout'
      | 'menu'
      | 'close'
    size?: number
  }>(),
  { size: 18 },
)
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.75"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <template v-if="name === 'workbench'">
      <rect x="3.5" y="3.5" width="7" height="7" rx="1.5" />
      <rect x="13.5" y="3.5" width="7" height="7" rx="1.5" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.5" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="1.5" />
    </template>
    <template v-else-if="name === 'calendar'">
      <rect x="3.5" y="5" width="17" height="15.5" rx="2" />
      <path d="M8 3.5v3M16 3.5v3M3.5 9.5h17" />
    </template>
    <template v-else-if="name === 'archive'">
      <path d="M4 8.5h16v11a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19.5z" />
      <path d="M3 4h18v4.5H3zM9.5 13h5" />
    </template>
    <template v-else-if="name === 'user'">
      <circle cx="12" cy="8.5" r="3.75" />
      <path d="M4.75 20.5c.9-3.4 3.7-5.25 7.25-5.25s6.35 1.85 7.25 5.25" />
    </template>
    <template v-else-if="name === 'sun'">
      <circle cx="12" cy="12" r="4" />
      <path
        d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4"
      />
    </template>
    <template v-else-if="name === 'shield'">
      <path d="M12 3.5l7 2.5v5.4c0 4.3-2.9 7.5-7 9.1-4.1-1.6-7-4.8-7-9.1V6z" />
      <path d="M9 12l2 2 4-4" />
    </template>
    <template v-else-if="name === 'sparkle'">
      <path d="M12 3.5l1.9 5.1L19 10.5l-5.1 1.9L12 17.5l-1.9-5.1L5 10.5l5.1-1.9z" />
      <path d="M18.5 16.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z" />
    </template>
    <template v-else-if="name === 'info'">
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 11v5.5M12 7.75h.01" />
    </template>
    <template v-else-if="name === 'alert'">
      <path d="M12 3.75L21 20.25H3z" />
      <path d="M12 9.5v4.25M12 17h.01" />
    </template>
    <template v-else-if="name === 'plus'">
      <path d="M12 5v14M5 12h14" />
    </template>
    <template v-else-if="name === 'arrow-right'">
      <path d="M4.5 12h15M13.5 5.5l6.5 6.5-6.5 6.5" />
    </template>
    <template v-else-if="name === 'refresh'">
      <path d="M20 12a8 8 0 1 1-2.35-5.65" />
      <path d="M20 4v4.5h-4.5" />
    </template>
    <template v-else-if="name === 'external'">
      <path d="M13.5 4.5H19.5V10.5" />
      <path d="M19.5 4.5L11 13" />
      <path
        d="M19.5 14.5v4a1.5 1.5 0 0 1-1.5 1.5H5.5A1.5 1.5 0 0 1 4 18.5V6a1.5 1.5 0 0 1 1.5-1.5h4"
      />
    </template>
    <template v-else-if="name === 'check'">
      <path d="M5 12.5l4.5 4.5L19 7.5" />
    </template>
    <template v-else-if="name === 'clock'">
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 7.5V12l3 1.75" />
    </template>
    <template v-else-if="name === 'file'">
      <path d="M6 3.5h7.5L19 9v11.5H6z" />
      <path d="M13.5 3.5V9H19M9 13h6M9 16.5h6" />
    </template>
    <template v-else-if="name === 'search'">
      <circle cx="11" cy="11" r="6.5" />
      <path d="M20 20l-3.75-3.75" />
    </template>
    <template v-else-if="name === 'chevron-right'">
      <path d="M9.5 5.5l6.5 6.5-6.5 6.5" />
    </template>
    <template v-else-if="name === 'chevron-left'">
      <path d="M14.5 5.5L8 12l6.5 6.5" />
    </template>
    <template v-else-if="name === 'chevron-down'">
      <path d="M5.5 9.5l6.5 6.5 6.5-6.5" />
    </template>
    <template v-else-if="name === 'pencil'">
      <path d="M4 20h4L18.5 9.5a2.12 2.12 0 0 0-3-3L5 17v3Z" />
      <path d="m13.5 6.5 4 4" />
    </template>
    <template v-else-if="name === 'more'">
      <circle cx="12" cy="5.5" r="1.5" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none" />
      <circle cx="12" cy="18.5" r="1.5" fill="currentColor" stroke="none" />
    </template>
    <template v-else-if="name === 'logout'">
      <path d="M9.5 4.5H6A1.5 1.5 0 0 0 4.5 6v12A1.5 1.5 0 0 0 6 19.5h3.5" />
      <path d="M14.5 8l4 4-4 4M18.5 12H9.5" />
    </template>
    <template v-else-if="name === 'menu'">
      <path d="M4 7h16M4 12h16M4 17h16" />
    </template>
    <template v-else-if="name === 'close'">
      <path d="M6 6l12 12M18 6L6 18" />
    </template>
  </svg>
</template>
