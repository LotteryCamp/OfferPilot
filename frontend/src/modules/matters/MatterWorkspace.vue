<script setup lang="ts">
import { computed, provide, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useWorkspace } from '../../app/useWorkspace'
import { matterPath } from '../../router/paths'
import AppIcon from '../../shared/ui/AppIcon.vue'
import StatePanel from '../../shared/ui/StatePanel.vue'
import MatterOverview from './MatterOverview.vue'
import { currentMatterKey } from './context'
import { describeFailure } from './errors'
import { matterStatusLabels, matterYearLabel } from './types'
import { useMatterRead } from './useMatterRead'

const route = useRoute()
const { mattersApi } = useWorkspace()
const workspaceTabs = [
  { path: 'overview', label: '事项概览' },
  { path: 'sources', label: '来源与条件' },
  { path: 'tasks', label: '阶段与任务' },
  { label: '材料写作台' },
  { path: 'plan', label: '候选计划' },
  { label: '归档记录' },
]
const matterId = computed(() => String(route.params.matterId))
const {
  data: matter,
  loading,
  error,
  reload,
} = useMatterRead(matterId, mattersApi ? (id, signal) => mattersApi.read(id, signal) : undefined)
provide(currentMatterKey, { matter, reload })
watch(
  () => route.name,
  (name) => {
    if (name === 'matter-overview') void reload()
  },
)
</script>

<template>
  <section class="page workspace-page">
    <Teleport v-if="matter" defer to="#active-workspace-name">{{ matter.goal }}</Teleport>
    <Teleport v-if="matter" defer to="#workspace-shortcuts">
      <div class="sidebar-workspaces">
        <p>我的工作区</p>
        <RouterLink class="current-workspace-link" :to="matterPath(matter.id)">
          <span class="shortcut-dot" aria-hidden="true" /> {{ matter.goal }}
        </RouterLink>
      </div>
    </Teleport>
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
      <div class="workspace-heading-actions">
        <RouterLink class="secondary-link" to="/matters">返回事项工作台</RouterLink>
        <RouterLink class="secondary-link" to="/matters/new">
          <AppIcon name="plus" :size="16" /> 新建工作区
        </RouterLink>
      </div>
    </div>
    <nav class="matter-tabs" aria-label="当前事项页面">
      <template v-for="tab in workspaceTabs" :key="tab.label">
        <RouterLink v-if="tab.path" class="matter-tab" :to="matterPath(matterId, tab.path)">{{
          tab.label
        }}</RouterLink>
        <span
          v-else
          class="matter-tab unavailable-tab"
          :aria-label="`${tab.label}尚未接入`"
          title="尚未接入"
        >
          {{ tab.label }}
        </span>
      </template>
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
.current-workspace-link {
  overflow-wrap: anywhere;
}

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

.workspace-heading-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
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

.unavailable-tab {
  color: var(--page2-muted);
  cursor: default;
  opacity: 0.65;
}

.unavailable-tab:hover {
  background: transparent;
  color: var(--page2-muted);
}

@media (max-width: 760px) {
  .workspace-heading {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
