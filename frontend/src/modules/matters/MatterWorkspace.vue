<script setup lang="ts">
import { computed, onBeforeUnmount, provide, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { useAnalysis } from '../analysis/useAnalysis'
import { useWorkspace } from '../../app/useWorkspace'
import { matterPath } from '../../router/paths'
import StatePanel from '../../shared/ui/StatePanel.vue'
import MatterOverview from './MatterOverview.vue'
import { currentMatterKey } from './context'
import { describeFailure } from './errors'
import { matterStatusLabels, matterYearLabel } from './types'
import { useMatterRead } from './useMatterRead'

const route = useRoute()
const router = useRouter()
const { mattersApi } = useWorkspace()
const workspaceTabs = [
  { path: 'overview', label: '事项概览' },
  { path: 'sources', label: '来源与条件' },
  { path: 'plan', label: '核查' },
  { path: 'tasks', label: '阶段与任务' },
  { path: 'materials', label: '材料写作台' },
]
const matterId = computed(() => String(route.params.matterId))
const {
  data: matter,
  loading,
  error,
  reload,
} = useMatterRead(matterId, mattersApi ? (id, signal) => mattersApi.read(id, signal) : undefined)
const analysis = useAnalysis(
  () => matterId.value,
  () => void reload(),
  (attempt) => {
    const target = {
      name: 'matter-plan',
      params: { matterId: attempt.matterId },
      query: { analysis: attempt.operationId },
    }
    if (route.name === 'matter-plan') void router.replace(target)
    else void router.push(target)
  },
)
const reviewLink = computed(() =>
  analysis.attempt.value
    ? {
        name: 'matter-plan',
        params: { matterId: matterId.value },
        query: { analysis: analysis.attempt.value.operationId },
      }
    : matterPath(matterId.value, 'plan'),
)
provide(currentMatterKey, { matter, reload, analysis })

function canLeave() {
  return (
    !analysis.busy.value ||
    window.confirm('分析正在后台进行。切换事项后，返回时需重新读取结果。是否离开？')
  )
}
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate((to, from) => to.params.matterId === from.params.matterId || canLeave())
function preventClose(event: BeforeUnloadEvent) {
  if (!analysis.busy.value) return
  event.preventDefault()
  event.returnValue = ''
}
window.addEventListener('beforeunload', preventClose)
onBeforeUnmount(() => window.removeEventListener('beforeunload', preventClose))
watch(
  () => route.name,
  (name) => {
    if (name === 'matter-overview') void reload()
  },
)
</script>

<template>
  <section class="page workspace-page">
    <div class="page-header workspace-heading">
      <div class="workspace-title">
        <h1>{{ matter?.goal ?? '事项工作区' }}</h1>
        <p v-if="matter" class="workspace-subtitle">
          <span>{{ matter.type_name }}</span>
          <span class="subtitle-sep" aria-hidden="true">·</span>
          <span>{{ matterYearLabel(matter.scope_year) }}</span>
          <span class="subtitle-sep" aria-hidden="true">·</span>
          <span class="workspace-status" :data-status="matter.status">
            <span class="status-dot" aria-hidden="true"></span>
            {{ matterStatusLabels[matter.status] }}
          </span>
        </p>
      </div>
    </div>
    <nav class="matter-tabs" aria-label="当前事项页面">
      <RouterLink
        v-for="tab in workspaceTabs"
        :key="tab.label"
        class="matter-tab"
        :to="tab.path === 'plan' ? reviewLink : matterPath(matterId, tab.path)"
      >
        <span v-if="tab.path === 'materials'" class="tab-star" aria-hidden="true">★</span>
        {{ tab.label }}
      </RouterLink>
    </nav>
    <MatterOverview v-if="!mattersApi && route.name === 'matter-overview'" />
    <StatePanel
      v-else-if="!mattersApi"
      kind="unavailable"
      title="当前事项尚未读取"
      description="事项服务尚未连接，暂时无法核实事项与访问范围。连接后可继续查看。"
    />
    <StatePanel v-else-if="loading && !matter" kind="loading" title="正在读取当前事项" />
    <StatePanel
      v-else-if="error"
      kind="error"
      title="无法进入当前事项"
      :description="describeFailure(error).message"
      retry
      @retry="reload"
    />
    <RouterView v-else-if="matter" :key="matterId" />
  </section>
</template>

<style scoped>
.workspace-title {
  min-width: 0;
}

.workspace-heading {
  align-items: flex-end;
  gap: var(--space-4);
}

.workspace-subtitle {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-label);
}

.subtitle-sep {
  color: var(--page2-muted);
  opacity: 0.6;
}

.workspace-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  color: var(--page2-brand);
}

.workspace-status .status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.workspace-status[data-status='draft'] {
  color: var(--warning-ink);
}

.workspace-status[data-status='paused'] {
  color: var(--info-ink);
}

.workspace-status[data-status='archived'],
.workspace-status[data-status='cancelled'] {
  color: var(--page2-muted);
}

.matter-tabs {
  display: flex;
  gap: var(--space-1);
  margin-bottom: var(--space-8);
  border-bottom: 1px solid var(--page2-line);
  overflow-x: auto;
  scrollbar-width: none;
}

.matter-tabs::-webkit-scrollbar {
  display: none;
}

.matter-tab {
  position: relative;
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  min-height: 44px;
  padding: 10px 14px;
  border-radius: var(--radius-control) var(--radius-control) 0 0;
  color: var(--page2-muted);
  font-size: var(--text-label);
  white-space: nowrap;
  transition:
    color var(--motion-fast) var(--ease-out),
    background-color var(--motion-fast) var(--ease-out);
}

.tab-star {
  margin-inline-end: 6px;
  color: var(--warning-ink);
}

.matter-tab:hover {
  background: var(--surface);
  color: var(--page2-brand);
  text-decoration: none;
}

.matter-tabs .router-link-exact-active {
  color: var(--page2-brand);
  font-weight: 600;
}

.matter-tabs .router-link-exact-active::after {
  content: '';
  position: absolute;
  right: 12px;
  bottom: -1px;
  left: 12px;
  height: 2px;
  border-radius: 2px;
  background: var(--page2-brand);
}

@media (max-width: 760px) {
  .workspace-heading {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
