<script setup lang="ts">
import { computed, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    name: string
    src: string | null
    size?: number
  }>(),
  { size: 32 },
)

const failed = ref(false)
watch(
  () => props.src,
  () => {
    failed.value = false
  },
)

const initial = computed(() => Array.from(props.name.trim())[0] ?? '?')
const imageSource = computed(() => (props.src && !failed.value ? props.src : null))
</script>

<template>
  <span
    class="user-avatar"
    :style="{
      width: `${size}px`,
      height: `${size}px`,
      fontSize: `${Math.round(size * 0.42)}px`,
    }"
    aria-hidden="true"
  >
    <img v-if="imageSource" :src="imageSource" alt="" @error="failed = true" />
    <template v-else>{{ initial }}</template>
  </span>
</template>

<style scoped>
.user-avatar {
  display: inline-grid;
  flex: 0 0 auto;
  overflow: hidden;
  place-items: center;
  border-radius: 50%;
  background: var(--avatar-bg, var(--page2-lavender));
  color: var(--avatar-ink, var(--page2-brand));
  font-weight: 700;
}

.user-avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
</style>
