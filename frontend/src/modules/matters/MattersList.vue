<script setup lang="ts">
import { ref } from 'vue'
import { useWorkspace } from '../../app/useWorkspace'
import { matterPath } from '../../router/paths'
import AppIcon from '../../shared/ui/AppIcon.vue'
import StatePanel from '../../shared/ui/StatePanel.vue'
import { describeFailure } from './errors'
import { matterStatusLabels, matterYearLabel, type Matter } from './types'
import { useMatterRead } from './useMatterRead'

const { mattersApi } = useWorkspace()
const { data, loading, error, reload } = useMatterRead(
  ref('matters'),
  mattersApi ? (_, signal) => mattersApi.list(signal) : undefined,
)

const workflow = ['建立独立工作区', '核对来源与条件', '确认计划与推进', '审阅材料并归档']

function scopeLocation(scope: Matter['scope_attrs']) {
  return [scope?.school, scope?.college]
    .filter((value): value is string => typeof value === 'string' && Boolean(value.trim()))
    .join(' · ')
}
</script>

<template>
  <section class="page workbench">
    <Teleport to="#workspace-shortcuts" defer>
      <div v-if="data?.length" class="sidebar-workspaces">
        <p>我的工作区</p>
        <RouterLink v-for="matter in data" :key="matter.id" :to="matterPath(matter.id)">
          <span class="shortcut-dot" aria-hidden="true" /> {{ matter.goal }}
        </RouterLink>
      </div>
    </Teleport>
    <div class="page-header workbench-heading">
      <div>
        <h1>事项工作台</h1>
        <p class="muted">从一项具体的机会开始，把要求、任务和材料放在一起。</p>
      </div>
      <RouterLink class="button-link" to="/matters/new">
        <AppIcon name="plus" :size="16" /> 新建工作区
      </RouterLink>
    </div>
    <div class="inline-note">
      <AppIcon name="info" :size="16" />
      <span>当前可新建推免事项。确认候选计划后，任务才会进入你的工作区。</span>
    </div>
    <StatePanel
      v-if="!mattersApi"
      kind="unavailable"
      title="暂时无法读取你的事项"
      description="事项服务尚未连接。你可以先填写新建表单，待服务连接后再保存。"
    />
    <StatePanel
      v-else-if="loading"
      kind="loading"
      title="正在读取事项"
      description="请稍候，正在获取你的工作区。"
    />
    <StatePanel
      v-else-if="error"
      kind="error"
      title="事项读取失败"
      :description="describeFailure(error).message"
      retry
      @retry="reload"
    />
    <StatePanel
      v-else-if="data?.length === 0"
      kind="empty"
      title="还没有事项"
      description="新建一个推免事项，开始整理你的准备工作。"
      ><RouterLink class="button-link" to="/matters/new">新建第一个事项</RouterLink></StatePanel
    >
    <div v-else-if="data" class="case-index" aria-label="事项列表">
      <p class="case-index-label">
        全部事项 <span class="numbers">{{ data.length }}</span>
      </p>
      <article v-for="matter in data" :key="matter.id" class="case-row">
        <RouterLink class="case-link" :to="matterPath(matter.id)">
          <div class="case-main">
            <div class="case-meta">
              <span class="case-status" :data-status="matter.status">
                <span class="status-dot" aria-hidden="true"></span>
                {{ matterStatusLabels[matter.status] }}
              </span>
              <span>{{ matter.type_name }}</span>
              <span>{{ matterYearLabel(matter.scope_year) }}</span>
            </div>
            <h2>{{ matter.goal }}</h2>
            <p v-if="scopeLocation(matter.scope_attrs)" class="case-scope">
              {{ scopeLocation(matter.scope_attrs) }}
            </p>
          </div>
          <div class="case-progress">
            <span class="case-progress-value numbers"
              >{{ matter.tasks.done }}<span>/{{ matter.tasks.total }}</span></span
            >
            <span class="case-progress-label">任务完成</span>
          </div>
          <span class="case-enter"> 进入工作区 <AppIcon name="arrow-right" :size="16" /> </span>
        </RouterLink>
      </article>
    </div>
    <section class="workflow-panel" aria-labelledby="workflow-title">
      <div class="workflow-head">
        <h2 id="workflow-title">先核对，再行动</h2>
        <p class="muted">Agent 负责取证与起草，每一步都由你确认。</p>
      </div>
      <ol>
        <li v-for="(step, index) in workflow" :key="step">
          <span class="workflow-step numbers" aria-hidden="true">{{ index + 1 }}</span>
          <strong>{{ step }}</strong>
        </li>
      </ol>
    </section>
  </section>
</template>

<style scoped>
.numbers {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}
.case-index {
  border-top: 1px solid var(--page2-line);
}
.case-index-label {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin: 0;
  padding: var(--space-4) 0 var(--space-2);
  color: var(--page2-muted);
  font-size: var(--text-small);
  letter-spacing: 0.04em;
}
.case-row {
  border-bottom: 1px solid var(--page2-line);
}
.case-link {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  align-items: center;
  gap: var(--space-6);
  padding: var(--space-6) var(--space-2);
  color: var(--page2-ink);
  transition:
    background-color var(--motion-fast) var(--ease-out),
    padding var(--motion-fast) var(--ease-out);
}
.case-link:hover {
  padding-inline: var(--space-4);
  background: var(--surface);
  text-decoration: none;
}
.case-link:hover h2 {
  color: var(--page2-brand);
}
.case-main {
  min-width: 0;
}
.case-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-1) var(--space-4);
  color: var(--page2-muted);
  font-size: var(--text-small);
}
.case-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  color: var(--page2-brand);
}
.case-status .status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}
.case-status[data-status='draft'] {
  color: var(--warning-ink);
}
.case-status[data-status='paused'] {
  color: var(--info-ink);
}
.case-status[data-status='archived'],
.case-status[data-status='cancelled'] {
  color: var(--page2-muted);
}
.case-main h2 {
  margin: var(--space-2) 0 var(--space-1);
  font-size: 1.375rem;
  overflow-wrap: anywhere;
}
.case-scope {
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-label);
  overflow-wrap: anywhere;
}
.case-progress {
  display: grid;
  justify-items: end;
  gap: 2px;
  min-width: 72px;
}
.case-progress-value {
  color: var(--page2-ink);
  font-size: 1.25rem;
  font-weight: 600;
  line-height: 1.2;
}
.case-progress-value span {
  color: var(--page2-muted);
  font-size: var(--text-label);
  font-weight: 400;
}
.case-progress-label {
  color: var(--page2-muted);
  font-size: var(--text-micro);
}
.case-enter {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--page2-brand);
  font-size: var(--text-small);
  font-weight: 600;
  white-space: nowrap;
}
.case-enter svg {
  transition: transform var(--motion-fast) var(--ease-out);
}
.case-link:hover .case-enter svg {
  transform: translateX(3px);
}
.workflow-panel {
  margin-top: var(--space-12);
  padding-top: var(--space-6);
  border-top: 1px solid var(--page2-line);
}
.workflow-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2) var(--space-6);
  margin-bottom: var(--space-6);
}
.workflow-head h2 {
  margin: 0;
}
.workflow-head p {
  max-width: 46ch;
  margin: 0;
  font-size: var(--text-label);
}
.workflow-panel ol {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4) var(--space-6);
  margin: 0;
  padding: 0;
  list-style: none;
}
.workflow-panel li {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
  font-size: var(--text-label);
}
.workflow-step {
  display: grid;
  flex: 0 0 26px;
  width: 26px;
  height: 26px;
  place-items: center;
  border: 1px solid var(--page2-line);
  border-radius: 50%;
  background: var(--surface);
  color: var(--page2-brand);
  font-size: var(--text-micro);
}
.workflow-panel strong {
  font-weight: 600;
  overflow-wrap: anywhere;
}
@media (max-width: 1000px) {
  .case-link {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .case-progress {
    display: none;
  }
  .workflow-panel ol {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 640px) {
  .case-link {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-3);
    padding-inline: 0;
  }
  .case-enter {
    justify-self: start;
  }
  .case-link:hover {
    padding-inline: var(--space-3);
  }
  .workflow-panel ol {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
