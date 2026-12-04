<script setup lang="ts">
import { computed, inject } from 'vue'
import { matterPath } from '../../router/paths'
import { getTasks } from '../plans/api'
import {
  discoveryStat,
  discoveryStatusLabels,
  isActiveDiscovery,
  readDiscoveries,
} from '../sources/discovery'
import { displayDate } from '../sources/presentation'
import { currentMatterKey } from './context'
import { milestoneDate } from './milestoneDate'
import { planStatusLabels } from './types'
import { useMatterRead } from './useMatterRead'

const context = inject(currentMatterKey)
if (!context) throw new Error('Current matter is required')
const { matter } = context
const datedTaskMatterId = computed(() => (matter.value?.tasks.total ? matter.value.id : ''))
const {
  data: milestoneTasks,
  loading: milestonesLoading,
  error: milestonesError,
} = useMatterRead(datedTaskMatterId, (id, signal) =>
  id ? getTasks(id, signal) : Promise.resolve([]),
)
const matterReadId = computed(() => matter.value?.id ?? '')
const {
  data: discoveryRuns,
  loading: discoveryLoading,
  error: discoveryReadError,
} = useMatterRead(matterReadId, (id, signal) =>
  id ? readDiscoveries(id, signal) : Promise.resolve([]),
)
const latestDiscovery = computed(() => discoveryRuns.value?.[0] ?? null)
const discoverySummary = computed(() => {
  const run = latestDiscovery.value
  if (!run) return ''
  const registered = discoveryStat(run, 'registered')
  const candidates = discoveryStat(run, 'candidates')
  return `${discoveryStatusLabels[run.status]} · 候选 ${candidates} 个 · 已登记 ${registered} 个来源`
})
const milestones = computed(() =>
  (milestoneTasks.value ?? [])
    .filter((task) => task.status !== 'done' && task.status !== 'cancelled')
    .flatMap((task) =>
      [
        { kind: 'suggested', value: task.suggested_date },
        { kind: 'official', value: task.official_deadline_at ?? task.official_deadline_date },
      ].flatMap(({ kind, value }) => {
        const date = milestoneDate(value)
        if (!value || !date) return []
        return {
          id: `${task.id}-${kind}`,
          title: task.title,
          value,
          fullDate: displayDate(value),
          day: date.slice(5).replace('-', '.'),
          sortKey: date,
          note: kind === 'official' ? '官方截止' : '建议准备日 · 非独立官方期限',
        }
      }),
    )
    .sort((left, right) => left.sortKey.localeCompare(right.sortKey)),
)
const scopeEntries = computed(() => Object.entries(matter.value?.scope_attrs ?? {}))
const scopeLabels = new Map([
  ['purpose', '办理路径'],
  ['home_school', '本校'],
  ['target_school', '目标学校'],
  ['school', '学校'],
  ['college', '学院'],
  ['program', '专业'],
  ['degree', '学位类型'],
])
const scopeValueLabels = new Map([
  ['recommendation', '本校推荐'],
  ['admission', '外校接收'],
  ['academic', '学术学位'],
  ['professional', '专业学位'],
])

function displayScopeValue(name: string, value: unknown) {
  if (typeof value !== 'string') return JSON.stringify(value)
  if (name === 'purpose' || name === 'degree') return scopeValueLabels.get(value) ?? value
  return value
}
</script>

<template>
  <div class="matter-overview">
    <div class="overview-summary">
      <section class="card overview-next" :role="matter ? undefined : 'status'">
        <header>
          <h2>{{ matter ? '核对适用范围' : '当前事项尚未读取' }}</h2>
          <p v-if="matter">核对官方通知的适用范围和要求，再确认候选计划。</p>
          <p v-else>事项服务尚未连接。适用范围、关键节点和工作区状态暂无法读取。</p>
        </header>
        <dl v-if="scopeEntries.length" class="overview-range">
          <div v-for="[name, value] in scopeEntries" :key="name">
            <dt>{{ scopeLabels.get(name) ?? name }}</dt>
            <dd>{{ displayScopeValue(name, value) }}</dd>
          </div>
        </dl>
        <p v-else-if="matter">当前事项暂无详细的适用范围，请对照官方来源核对。</p>
        <RouterLink v-if="matter" class="button-link" :to="matterPath(matter.id, 'sources')">
          查看来源与条件
        </RouterLink>
      </section>

      <section class="card overview-milestones">
        <h2>关键节点</h2>
        <p v-if="!matter" role="status">事项信息暂未读取，关键节点暂不可查。</p>
        <p v-else-if="milestonesLoading" role="status">正在读取关键节点…</p>
        <p v-else-if="milestonesError" role="status">暂时无法读取任务日期。</p>
        <ul v-else-if="milestones.length" class="milestone-list">
          <li v-for="milestone in milestones.slice(0, 3)" :key="milestone.id">
            <time :datetime="milestone.value" class="milestone-day">{{ milestone.day }}</time>
            <div class="milestone-body">
              <p class="milestone-title">{{ milestone.title }}</p>
              <p class="milestone-note">{{ milestone.note }} · {{ milestone.fullDate }}</p>
            </div>
          </li>
        </ul>
        <p v-else-if="matter.tasks.total > 0 || milestoneTasks?.length" role="status">
          暂无可展示的任务日期，请在正式任务中核对状态与时间。
        </p>
        <ul v-else class="milestone-list">
          <li>
            <span class="milestone-day">待定</span>
            <div class="milestone-body">
              <p class="milestone-title">核对专业排名</p>
              <p class="milestone-note">建议准备事项 · 核对名次与参与排名的总人数</p>
            </div>
          </li>
          <li>
            <span class="milestone-day">待定</span>
            <div class="milestone-body">
              <p class="milestone-title">核对官方截止时间</p>
              <p class="milestone-note">查看适用通知 · 以官方公布日期为准</p>
            </div>
          </li>
        </ul>
        <RouterLink
          v-if="
            matter &&
            (milestones.length > 3 ||
              milestonesError ||
              (!milestones.length && (matter.tasks.total > 0 || milestoneTasks?.length)))
          "
          class="overview-link"
          :to="matterPath(matter.id, 'tasks')"
        >
          查看正式任务
        </RouterLink>
      </section>
    </div>

    <section class="card overview-state">
      <h2>工作区当前状态</h2>
      <div class="overview-records">
        <section class="overview-metric" :data-status="matter?.latest_plan?.status">
          <h3>计划</h3>
          <p class="overview-metric-value">
            {{
              matter?.latest_plan
                ? planStatusLabels[matter.latest_plan.status]
                : matter
                  ? '未生成'
                  : '未读取'
            }}
          </p>
          <p v-if="matter?.latest_plan" class="muted">
            当前版本 v{{ matter.latest_plan.version_no }}
          </p>
          <p v-else-if="matter" class="muted">本人确认候选计划后生成正式任务。</p>
          <RouterLink v-if="matter" class="overview-link" :to="matterPath(matter.id, 'plan')">
            查看计划
          </RouterLink>
        </section>

        <section class="overview-metric">
          <h3>阶段与任务</h3>
          <p class="overview-metric-value">
            {{ matter ? `${matter.tasks.done} / ${matter.tasks.total}` : '未读取' }}
            <span v-if="matter" class="overview-metric-unit"> 项已完成</span>
          </p>
          <p v-if="matter" class="muted">待完成 {{ matter.tasks.open }} 项</p>
          <progress
            v-if="matter && matter.tasks.total > 0"
            class="overview-task-progress"
            :value="matter.tasks.done"
            :max="matter.tasks.total"
            aria-label="正式任务完成进度"
          ></progress>
          <RouterLink v-if="matter" class="overview-link" :to="matterPath(matter.id, 'tasks')">
            查看正式任务
          </RouterLink>
        </section>

        <section class="overview-record">
          <div class="overview-record-heading">
            <h3>来源查找与巡检</h3>
            <p class="overview-status" :data-status="latestDiscovery?.status">
              {{
                latestDiscovery
                  ? discoveryStatusLabels[latestDiscovery.status]
                  : matter
                    ? '尚未查找'
                    : '未读取'
              }}
            </p>
          </div>
          <p v-if="discoveryLoading" role="status" class="muted">正在读取来源处理状态…</p>
          <p v-else-if="discoveryReadError" role="status" class="muted">
            暂时无法读取来源处理状态。
          </p>
          <template v-else-if="matter">
            <p class="muted">{{ discoverySummary || '尚未发起自动查找。' }}</p>
            <p v-if="latestDiscovery" class="muted">
              {{ displayDate(latestDiscovery.created_at) }}
              <template v-if="isActiveDiscovery(latestDiscovery.status)"> · 正在后台执行</template>
            </p>
            <p v-if="latestDiscovery?.error" class="muted">
              {{ latestDiscovery.error.message }}
            </p>
            <p class="muted">定时巡检{{ matter.patrol_enabled ? '已开启' : '未开启' }}</p>
            <RouterLink class="overview-link" :to="matterPath(matter.id, 'sources')">
              查看来源与条件
            </RouterLink>
          </template>
          <p v-else class="muted">事项信息暂未读取，来源处理状态暂不可查。</p>
        </section>
      </div>
    </section>
  </div>
</template>

<style scoped>
.matter-overview {
  container: matter-overview / inline-size;
  display: grid;
  gap: var(--space-6);
  min-width: 0;
}

.matter-overview p {
  margin: 0;
  overflow-wrap: anywhere;
}

.overview-summary {
  display: grid;
  gap: var(--space-6);
}

.overview-next {
  display: grid;
  align-content: start;
  justify-items: start;
  gap: var(--space-4);
  padding: var(--space-8);
  border-color: var(--review-line);
  background: var(--page2-lavender);
}

.overview-next h2 {
  margin-bottom: 0;
  color: var(--page2-brand);
}

.overview-next header p {
  margin-top: var(--space-2);
  max-width: 65ch;
  color: var(--page2-muted);
}

.overview-range {
  display: grid;
  gap: 0 var(--space-6);
  width: 100%;
  margin: 0;
}

.overview-range > div {
  display: grid;
  grid-template-columns: minmax(0, 5em) minmax(0, 1fr);
  align-items: baseline;
  gap: var(--space-2);
  padding-block: var(--space-2);
  border-top: 1px solid var(--review-line);
}

.overview-range dt,
.overview-range dd {
  overflow-wrap: anywhere;
}

.overview-range dt {
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.overview-range dd {
  margin: 0;
  color: var(--page2-ink);
  font-size: var(--text-label);
}

.overview-milestones {
  display: grid;
  align-content: start;
  gap: var(--space-2);
  border-color: var(--context-line);
  background: var(--context-bg);
  color: var(--context-ink);
}

.overview-milestones h2 {
  margin: 0 0 var(--space-1);
  color: var(--context-ink);
}

.milestone-list {
  display: grid;
  margin: var(--space-2) 0 0;
  padding: 0;
  list-style: none;
}

.milestone-list li {
  display: grid;
  grid-template-columns: 56px minmax(0, 1fr);
  gap: var(--space-3);
  padding: var(--space-3) 0;
  border-top: 1px solid var(--context-line);
}

.milestone-day {
  color: var(--context-ink);
  font-family: var(--font-mono);
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  line-height: 1.5;
}

.milestone-title {
  margin: 0;
  font-size: var(--text-label);
  font-weight: 600;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.milestone-note {
  margin: var(--space-1) 0 0;
  color: var(--context-ink);
  font-size: var(--text-small);
  opacity: 0.82;
  overflow-wrap: anywhere;
}

.overview-state h2 {
  margin-bottom: var(--space-2);
}

.overview-records {
  display: grid;
  gap: 0 var(--space-8);
  min-width: 0;
}

.overview-metric,
.overview-record {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-1);
  min-width: 0;
  padding: var(--space-4) 0 var(--space-2);
  border-top: 1px solid var(--page2-line);
}

.overview-metric h3,
.overview-record h3 {
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
  font-weight: 500;
}

.overview-metric-value {
  margin: var(--space-1) 0 0;
  color: var(--page2-ink);
  font-family: var(--font-mono);
  font-size: 1.5rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  line-height: 1.3;
}

.overview-metric[data-status='pending'] .overview-metric-value {
  color: var(--warning-ink);
}

.overview-metric[data-status='expired'] .overview-metric-value {
  color: var(--danger-ink);
}

.overview-metric > .muted {
  font-size: var(--text-small);
}

.overview-metric-unit {
  font-size: var(--text-small);
  color: var(--page2-muted);
}

.overview-task-progress {
  display: block;
  appearance: none;
  width: 100%;
  height: 5px;
  margin-block: var(--space-2) var(--space-1);
  overflow: hidden;
  border: 0;
  border-radius: var(--radius-control);
  background: var(--page2-lavender);
}

.overview-task-progress::-webkit-progress-bar {
  background: var(--page2-lavender);
}

.overview-task-progress::-webkit-progress-value {
  border-radius: var(--radius-control);
  background: var(--page2-brand);
}

.overview-task-progress::-moz-progress-bar {
  border-radius: var(--radius-control);
  background: var(--page2-brand);
}

.overview-record {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-2);
  min-width: 0;
  padding-block: var(--space-4);
  border-top: 1px solid var(--page2-line);
}

.overview-record:last-child {
  padding-bottom: 0;
}

.overview-record h3 {
  margin: 0;
}

.overview-record-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
  width: 100%;
}

.overview-status {
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-control);
  background: var(--surface-muted);
  color: var(--page2-ink);
  font-size: var(--text-small);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.overview-link {
  display: inline-flex;
  align-items: center;
  min-height: 40px;
  margin-top: var(--space-1);
  color: var(--page2-brand);
  font-size: var(--text-label);
  font-weight: 600;
}

.overview-link:hover {
  text-decoration: underline;
}

@container matter-overview (min-width: 44rem) {
  .overview-summary {
    grid-template-columns: minmax(0, 1.35fr) minmax(15rem, 0.65fr);
  }

  .overview-records {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@container matter-overview (min-width: 53rem) {
  .overview-range {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
