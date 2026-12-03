<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElButton } from 'element-plus'
import { useWorkspace } from '../../app/useWorkspace'
import { matterPath } from '../../router/paths'
import AppIcon from '../../shared/ui/AppIcon.vue'
import StatePanel from '../../shared/ui/StatePanel.vue'
import { getTasks, planError } from '../plans/api'
import { statusLabel } from '../sources/presentation'
import { describeFailure } from './errors'
import {
  calendarCells,
  countUndatedTasks,
  daysInMonth,
  entriesByDate,
  monthLabel,
  monthOf,
  relativeDayLabel,
  shanghaiToday,
  shiftMonth,
  taskTimelineEntries,
  timelineDateLabel,
  timelineDays,
  timelineTime,
  type CalendarCell,
  type TimelineEntry,
} from './timeline'
import type { Matter } from './types'
import { useMatterRead } from './useMatterRead'

interface TimelineRead {
  matters: Matter[]
  entries: TimelineEntry[]
  undated: number
  failures: { matter: Matter; error: unknown }[]
}

const { mattersApi } = useWorkspace()
const initialToday = shanghaiToday()
const today = ref(initialToday)
const selectedDate = ref(initialToday)
const visibleMonth = ref(monthOf(initialToday))
const weekdays = ['一', '二', '三', '四', '五', '六', '日'] as const

const { data, loading, error, reload } = useMatterRead<TimelineRead>(
  ref('timeline'),
  mattersApi
    ? async (_key, signal) => {
        const matters = await mattersApi.list(signal)
        const included = matters.filter(
          (matter) => matter.status === 'draft' || matter.status === 'active',
        )
        const reads = await Promise.all(
          included.map(async (matter) => {
            try {
              return { matter, tasks: await getTasks(matter.id, signal) }
            } catch (failure) {
              return { matter, failure }
            }
          }),
        )
        const entries: TimelineEntry[] = []
        const failures: TimelineRead['failures'] = []
        let undated = 0
        for (const read of reads) {
          if ('failure' in read) {
            failures.push({ matter: read.matter, error: read.failure })
            continue
          }
          entries.push(...taskTimelineEntries(read.matter, read.tasks))
          undated += countUndatedTasks(read.tasks)
        }
        today.value = shanghaiToday()
        return { matters: included, entries, undated, failures }
      }
    : undefined,
)

const byDate = computed(() => entriesByDate(data.value?.entries ?? []))
const cells = computed(() => calendarCells(visibleMonth.value, byDate.value, today.value))
const monthEntryCount = computed(() => {
  const prefix = `${visibleMonth.value.year}-${String(visibleMonth.value.month).padStart(2, '0')}`
  return (data.value?.entries ?? []).filter((entry) => entry.date.startsWith(prefix)).length
})
const selectedEntries = computed(() => byDate.value.get(selectedDate.value) ?? [])
const selectedDays = computed(() => timelineDays(selectedDate.value, today.value))
const selectedRelative = computed(() => relativeDayLabel(selectedDays.value))
const selectedState = computed<'overdue' | 'today' | 'upcoming'>(() =>
  selectedDays.value < 0 ? 'overdue' : selectedDays.value === 0 ? 'today' : 'upcoming',
)
const selectedLabel = computed(() => timelineDateLabel(selectedDate.value))
const emptyAgendaText = computed(() =>
  selectedState.value === 'today'
    ? '今天没有任务日期。'
    : '当天没有任务日期。选择带标记的日期查看安排。',
)
const failureNames = computed(() => data.value?.failures.map(({ matter }) => matter.goal) ?? [])
const allFailed = computed(() => {
  const value = data.value
  return Boolean(
    value && value.matters.length > 0 && value.failures.length === value.matters.length,
  )
})
const emptyDescription = computed(() => {
  const base = '进行中与草稿事项的未完成任务尚未提供官方截止或建议准备日。'
  return failureNames.value.length
    ? `${base} 以下事项的任务日期暂不可用：${failureNames.value.join('、')}。`
    : base
})

function moveMonth(delta: number) {
  const next = shiftMonth(visibleMonth.value, delta)
  visibleMonth.value = next
  const day = Math.min(Number(selectedDate.value.slice(8, 10)), daysInMonth(next.year, next.month))
  selectedDate.value = `${next.year}-${String(next.month).padStart(2, '0')}-${String(day).padStart(
    2,
    '0',
  )}`
}

function goToday() {
  const current = shanghaiToday()
  today.value = current
  selectedDate.value = current
  visibleMonth.value = monthOf(current)
}

function selectDate(date: string) {
  selectedDate.value = date
  const month = monthOf(date)
  if (month.year !== visibleMonth.value.year || month.month !== visibleMonth.value.month) {
    visibleMonth.value = month
  }
}

function cellLabel(cell: CalendarCell) {
  const parts = [
    timelineDateLabel(cell.date).full,
    cell.entries.length ? `${cell.entries.length} 项任务` : '无任务',
  ]
  if (cell.date === today.value) parts.push('今天')
  if (cell.overdue) parts.push('已逾期')
  return parts.join('，')
}
</script>

<template>
  <section class="page timeline-page">
    <div class="page-header timeline-heading">
      <div>
        <h1>时间总览</h1>
        <p class="muted">
          以月历查看进行中与草稿事项中未完成任务的官方截止和建议准备日，选择日期查看当天安排。建议准备日用于安排节奏，以官方原文为准。
        </p>
      </div>
      <ElButton :loading="loading" :disabled="!mattersApi" @click="reload">重新读取</ElButton>
    </div>

    <StatePanel
      v-if="!mattersApi"
      kind="unavailable"
      title="暂时无法读取时间总览"
      description="事项服务尚未连接，待服务连接后可汇总各事项的日期。"
    />
    <StatePanel
      v-else-if="loading && !data"
      kind="loading"
      title="正在汇总时间"
      description="请稍候，正在读取进行中与草稿事项的任务日期。"
    />
    <StatePanel
      v-else-if="error"
      kind="error"
      title="时间总览读取失败"
      :description="describeFailure(error).message"
      retry
      @retry="reload"
    />
    <StatePanel
      v-else-if="allFailed"
      kind="error"
      title="无法读取任务日期"
      :description="planError(data?.failures[0]?.error)"
      retry
      @retry="reload"
    />
    <StatePanel
      v-else-if="data && !data.matters.length"
      kind="empty"
      title="还没有可查看的事项"
      description="新建或启用一个事项后，其任务的日期会汇总到这里。"
    >
      <RouterLink class="button-link" to="/matters/new">新建工作区</RouterLink>
    </StatePanel>
    <StatePanel
      v-else-if="data && !data.entries.length"
      kind="empty"
      title="暂无可展示的日期"
      :description="emptyDescription"
      :retry="Boolean(data.failures.length)"
      @retry="reload"
    >
      <RouterLink v-if="!data.failures.length" class="secondary-link" to="/matters">
        返回事项工作台
      </RouterLink>
    </StatePanel>

    <template v-else-if="data">
      <section v-if="data.failures.length" class="timeline-alert" role="status">
        <div>
          <strong>部分事项的日期未能读取</strong>
          <p>{{ failureNames.join('、') }} 的任务日期暂不可用，其余日期已照常汇总。</p>
        </div>
        <ElButton @click="reload">重新读取</ElButton>
      </section>

      <div class="timeline-layout">
        <section class="card timeline-calendar" aria-labelledby="timeline-month">
          <header class="calendar-head">
            <div class="calendar-title">
              <h2 id="timeline-month">{{ monthLabel(visibleMonth) }}</h2>
              <span class="calendar-count">
                {{ monthEntryCount ? `${monthEntryCount} 项` : '无任务' }}
              </span>
            </div>
            <div class="calendar-nav">
              <ElButton title="上个月" aria-label="上个月" @click="moveMonth(-1)">
                <AppIcon name="chevron-left" :size="16" />
              </ElButton>
              <ElButton @click="goToday">今天</ElButton>
              <ElButton title="下个月" aria-label="下个月" @click="moveMonth(1)">
                <AppIcon name="chevron-right" :size="16" />
              </ElButton>
            </div>
          </header>

          <div class="calendar-weekdays" aria-hidden="true">
            <span v-for="weekday in weekdays" :key="weekday">{{ weekday }}</span>
          </div>

          <div class="calendar-grid" :aria-label="`${monthLabel(visibleMonth)}日历`">
            <button
              v-for="cell in cells"
              :key="cell.date"
              type="button"
              class="calendar-day"
              :data-outside="cell.inMonth ? undefined : 'true'"
              :data-today="cell.date === today ? 'true' : undefined"
              :data-overdue="cell.overdue ? 'true' : undefined"
              :data-selected="cell.date === selectedDate ? 'true' : undefined"
              :aria-pressed="cell.date === selectedDate"
              :aria-label="cellLabel(cell)"
              @click="selectDate(cell.date)"
            >
              <span class="calendar-day-number">{{ cell.day }}</span>
              <span v-if="cell.entries.length" class="calendar-dots" aria-hidden="true">
                <span
                  v-for="entry in cell.entries.slice(0, 3)"
                  :key="entry.id"
                  class="calendar-dot"
                  :data-kind="entry.kind"
                />
                <span v-if="cell.entries.length > 3" class="calendar-more">
                  +{{ cell.entries.length - 3 }}
                </span>
              </span>
            </button>
          </div>
        </section>

        <section class="card timeline-agenda" aria-labelledby="timeline-agenda-title">
          <header class="agenda-head">
            <p class="eyebrow">当天安排</p>
            <div class="agenda-title">
              <h2 id="timeline-agenda-title">{{ selectedLabel.full }}</h2>
              <span v-if="selectedEntries.length" class="agenda-count">
                {{ selectedEntries.length }} 项
              </span>
            </div>
            <span class="agenda-relative" :data-state="selectedState">
              {{ selectedRelative }}
            </span>
          </header>

          <ul v-if="selectedEntries.length" class="agenda-entries">
            <li v-for="entry in selectedEntries" :key="entry.id" class="agenda-entry">
              <RouterLink class="agenda-entry-link" :to="matterPath(entry.matterId, 'tasks')">
                <span class="agenda-entry-top">
                  <span class="timeline-kind" :data-kind="entry.kind">
                    {{ entry.kind === 'official' ? '官方截止' : '建议准备日' }}
                  </span>
                  <span class="agenda-entry-actions">
                    <span class="timeline-status" :data-status="entry.status">
                      {{ statusLabel('task', entry.status) }}
                    </span>
                    <AppIcon name="arrow-right" :size="14" />
                  </span>
                </span>
                <span class="agenda-entry-title">{{ entry.title }}</span>
                <span class="agenda-entry-meta">
                  <span>{{ entry.matterGoal }}</span>
                  <span v-if="timelineTime(entry.value)" class="timeline-time">
                    {{ timelineTime(entry.value) }}（北京时间）
                  </span>
                </span>
              </RouterLink>
            </li>
          </ul>
          <p v-else class="agenda-empty">{{ emptyAgendaText }}</p>
        </section>
      </div>

      <p v-if="data.undated" class="timeline-note muted">
        另有 {{ data.undated }} 项未完成的任务未提供日期，未列入时间总览。
      </p>
    </template>
  </section>
</template>

<style scoped>
.timeline-heading {
  align-items: flex-start;
}

.timeline-heading p {
  max-width: 68ch;
  margin-top: var(--space-1);
  line-height: 1.65;
}

.timeline-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(320px, 400px);
  align-items: start;
  gap: var(--space-5);
}

.timeline-calendar,
.timeline-agenda {
  min-width: 0;
  padding: var(--space-5);
}

.calendar-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}

.calendar-title {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: var(--space-3);
}

.calendar-title h2 {
  margin: 0;
  line-height: 1.2;
}

.calendar-count,
.agenda-count {
  display: inline-flex;
  height: 24px;
  align-items: center;
  padding: 0 9px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-pill);
  background: var(--surface);
  color: var(--page2-muted);
  font-family: var(--font-mono);
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  line-height: 1;
  white-space: nowrap;
}

.calendar-nav {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: var(--space-2);
}

.calendar-nav .el-button {
  min-width: 40px;
}

.calendar-nav .el-button + .el-button {
  margin-left: 0;
}

.calendar-weekdays {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 4px;
  margin-bottom: var(--space-1);
  color: var(--page2-muted);
  font-size: var(--text-micro);
  text-align: center;
}

.calendar-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 4px;
}

.calendar-day {
  display: flex;
  min-width: 0;
  min-height: 72px;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-2);
  padding: 6px;
  border: 1px solid transparent;
  border-radius: var(--radius-control);
  background: transparent;
  color: var(--page2-ink);
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--ease-out),
    border-color var(--motion-fast) var(--ease-out),
    color var(--motion-fast) var(--ease-out);
}

.calendar-day:hover {
  background: var(--surface-muted);
}

.calendar-day:focus-visible {
  outline: 3px solid var(--focus-ring);
  outline-offset: 2px;
}

.calendar-day[data-selected='true'] {
  border-color: var(--iris);
  background: var(--page2-lavender);
}

.calendar-day[data-outside='true'] {
  opacity: 0.45;
}

.calendar-day[data-overdue='true']:not([data-selected='true']) {
  color: var(--page2-muted);
}

.calendar-day[data-overdue='true'] .calendar-dots {
  opacity: 0.65;
}

.calendar-day-number {
  display: inline-flex;
  min-width: 24px;
  height: 24px;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  font-family: var(--font-mono);
  font-size: var(--text-small);
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  line-height: 1;
}

.calendar-day[data-today='true'] .calendar-day-number {
  background: var(--page2-brand);
  color: #fff;
}

.calendar-dots {
  display: flex;
  align-items: center;
  gap: 3px;
  margin-top: auto;
}

.calendar-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.calendar-dot[data-kind='official'] {
  background: var(--warning-ink);
}

.calendar-dot[data-kind='suggested'] {
  background: var(--iris);
}

.calendar-more {
  color: var(--page2-muted);
  font-family: var(--font-mono);
  font-size: 0.625rem;
  line-height: 1;
}

.agenda-head {
  display: grid;
  gap: var(--space-2);
  margin-bottom: var(--space-4);
}

.agenda-head .eyebrow {
  margin: 0;
}

.agenda-title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
}

.agenda-title h2 {
  margin: 0;
  font-size: 1.25rem;
  line-height: 1.25;
}

.agenda-relative {
  display: inline-flex;
  justify-self: start;
  min-height: 24px;
  align-items: center;
  padding: 2px 10px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-pill);
  background: var(--surface-muted);
  color: var(--page2-muted);
  font-size: var(--text-small);
  font-weight: 600;
  line-height: 1.4;
}

.agenda-relative[data-state='overdue'] {
  border-color: var(--danger-line);
  background: var(--danger-bg);
  color: var(--danger-ink);
}

.agenda-relative[data-state='today'] {
  border-color: var(--marker-line);
  background: var(--marker);
  color: var(--warning-ink);
}

.agenda-relative[data-state='upcoming'] {
  border-color: var(--review-line);
  background: var(--page2-lavender);
  color: var(--page2-brand);
}

.agenda-entries {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding: 0;
  list-style: none;
}

.agenda-entry {
  min-width: 0;
}

.agenda-entry-link {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: inherit;
  transition:
    background-color var(--motion-fast) var(--ease-out),
    border-color var(--motion-fast) var(--ease-out);
}

.agenda-entry-link:hover {
  border-color: var(--iris);
  background: var(--page2-lavender);
  text-decoration: none;
}

.agenda-entry-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

.agenda-entry-actions {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--page2-muted);
}

.agenda-entry-title {
  font-size: var(--text-body);
  font-weight: 600;
  line-height: 1.45;
  overflow-wrap: anywhere;
  transition: color var(--motion-fast) var(--ease-out);
}

.agenda-entry-link:hover .agenda-entry-title {
  color: var(--page2-brand);
}

.agenda-entry-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-1) var(--space-3);
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.5;
}

.agenda-entry-meta > span:first-child {
  overflow-wrap: anywhere;
}

.agenda-empty {
  margin: 0;
  padding: var(--space-5) 0;
  color: var(--page2-muted);
  font-size: var(--text-label);
  line-height: 1.65;
}

.timeline-kind {
  display: inline-flex;
  min-height: 24px;
  align-items: center;
  padding: 2px 8px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface-muted);
  color: var(--page2-muted);
  font-size: var(--text-small);
  font-weight: 600;
  white-space: nowrap;
}

.timeline-kind[data-kind='official'] {
  border-color: var(--warning-line);
  background: var(--warning-bg);
  color: var(--warning-ink);
}

.timeline-status {
  color: var(--page2-muted);
  font-size: var(--text-small);
  font-weight: 600;
  white-space: nowrap;
}

.timeline-status[data-status='ready'] {
  color: var(--success-ink);
}

.timeline-status[data-status='in_progress'] {
  color: var(--detail-ink);
}

.timeline-status[data-status='blocked'] {
  color: var(--danger-ink);
}

.timeline-time {
  color: var(--page2-muted);
  font-family: var(--font-mono);
  font-size: var(--text-micro);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.timeline-alert {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-5);
  padding: var(--space-4) var(--space-5);
  border: 1px solid var(--warning-line);
  border-radius: var(--radius-panel);
  background: var(--warning-bg);
  color: var(--warning-ink);
}

.timeline-alert > div {
  min-width: 0;
}

.timeline-alert p {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.timeline-note {
  margin: var(--space-4) 0 0;
  font-size: var(--text-small);
}

@media (max-width: 1100px) {
  .timeline-layout {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 700px) {
  .timeline-heading {
    gap: var(--space-4);
  }

  .timeline-calendar,
  .timeline-agenda {
    padding: var(--space-4);
  }

  .calendar-head {
    align-items: flex-start;
  }

  .calendar-title h2 {
    font-size: 1.125rem;
  }

  .calendar-nav .el-button {
    min-width: 36px;
    padding-inline: 10px;
  }

  .calendar-day {
    min-height: 52px;
    gap: 2px;
    padding: 4px;
  }

  .calendar-day-number {
    min-width: 22px;
    height: 22px;
    font-size: var(--text-micro);
  }

  .calendar-dot {
    width: 5px;
    height: 5px;
  }

  .calendar-more {
    font-size: 0.5625rem;
  }
}
</style>
