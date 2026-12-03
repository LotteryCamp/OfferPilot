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
  countUndatedTasks,
  groupTimeline,
  relativeDayLabel,
  shanghaiToday,
  taskTimelineEntries,
  timelineDateLabel,
  timelineTime,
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
const today = ref(shanghaiToday())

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

const sections = computed(() => groupTimeline(data.value?.entries ?? [], today.value))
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
</script>

<template>
  <section class="page timeline-page">
    <div class="page-header timeline-heading">
      <div>
        <h1>时间总览</h1>
        <p class="muted">
          汇总进行中与草稿事项中未完成任务的官方截止和建议准备日。建议准备日用于安排节奏，以官方原文为准。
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

      <div class="timeline" :aria-busy="loading">
        <section
          v-for="section in sections"
          :key="section.key"
          class="timeline-section"
          :data-section="section.key"
        >
          <h2 class="timeline-section-title">
            {{ section.label }}
            <span class="timeline-section-count numbers">
              {{ section.groups.reduce((total, group) => total + group.entries.length, 0) }}
            </span>
          </h2>
          <section v-for="group in section.groups" :key="group.date" class="timeline-day">
            <header class="timeline-day-head">
              <time :datetime="group.date" class="timeline-day-date numbers">
                {{ timelineDateLabel(group.date).short }}
              </time>
              <span class="timeline-day-full">{{ timelineDateLabel(group.date).full }}</span>
              <span class="timeline-relative" :data-section="section.key">
                {{ relativeDayLabel(group.relativeDays) }}
              </span>
            </header>
            <ul class="timeline-entries">
              <li v-for="entry in group.entries" :key="entry.id" class="timeline-entry">
                <RouterLink class="timeline-entry-link" :to="matterPath(entry.matterId, 'tasks')">
                  <span class="timeline-kind" :data-kind="entry.kind">
                    {{ entry.kind === 'official' ? '官方截止' : '建议准备日' }}
                  </span>
                  <span class="timeline-entry-body">
                    <span class="timeline-entry-title">{{ entry.title }}</span>
                    <span class="timeline-entry-matter">{{ entry.matterGoal }}</span>
                  </span>
                  <span class="timeline-entry-meta">
                    <span class="timeline-status" :data-status="entry.status">
                      {{ statusLabel('task', entry.status) }}
                    </span>
                    <span v-if="timelineTime(entry.value)" class="timeline-time">
                      {{ timelineTime(entry.value) }}（北京时间）
                    </span>
                  </span>
                  <AppIcon class="timeline-arrow" name="arrow-right" :size="16" />
                </RouterLink>
              </li>
            </ul>
          </section>
        </section>
        <p v-if="data.undated" class="timeline-note muted">
          另有 {{ data.undated }} 项未完成的任务未提供日期，未列入时间总览。
        </p>
      </div>
    </template>
  </section>
</template>

<style scoped>
.numbers {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.timeline-heading {
  align-items: flex-start;
}

.timeline-heading p {
  max-width: 64ch;
  margin-top: var(--space-1);
  line-height: 1.65;
}

.timeline {
  display: grid;
  gap: var(--space-8);
}

.timeline-section {
  display: grid;
  gap: var(--space-3);
}

.timeline-section-title {
  display: flex;
  align-items: baseline;
  gap: var(--space-3);
  margin: 0;
  color: var(--page2-brand);
}

.timeline-section[data-section='overdue'] .timeline-section-title {
  color: var(--danger-ink);
}

.timeline-section-count {
  display: inline-flex;
  min-width: 28px;
  height: 24px;
  align-items: center;
  justify-content: center;
  padding: 0 8px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-pill);
  background: var(--surface);
  color: var(--page2-muted);
  font-size: var(--text-small);
  font-weight: 600;
}

.timeline-day {
  display: grid;
  grid-template-columns: 168px minmax(0, 1fr);
  gap: var(--space-5);
  padding: var(--space-5) var(--space-6);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
  background: var(--surface);
}

.timeline-day-head {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--space-1);
}

.timeline-day-date {
  color: var(--page2-brand);
  font-size: 1.5rem;
  font-weight: 600;
  line-height: 1.1;
}

.timeline-day-full {
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.5;
  white-space: nowrap;
}

.timeline-relative {
  display: inline-flex;
  min-height: 24px;
  align-items: center;
  margin-top: var(--space-1);
  padding: 2px 10px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-pill);
  background: var(--surface-muted);
  color: var(--page2-muted);
  font-size: var(--text-small);
  font-weight: 600;
  line-height: 1.4;
}

.timeline-relative[data-section='overdue'] {
  border-color: var(--danger-line);
  background: var(--danger-bg);
  color: var(--danger-ink);
}

.timeline-relative[data-section='today'] {
  border-color: var(--marker-line);
  background: var(--marker);
  color: var(--warning-ink);
}

.timeline-entries {
  display: grid;
  margin: 0;
  padding: 0;
  list-style: none;
}

.timeline-entry + .timeline-entry {
  border-top: 1px solid var(--page2-line);
}

.timeline-entry-link {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto auto;
  align-items: center;
  gap: var(--space-3);
  min-height: 56px;
  padding: var(--space-3) 0;
  color: inherit;
}

.timeline-entry-link:hover {
  text-decoration: none;
}

.timeline-entry-link:hover .timeline-entry-title {
  color: var(--page2-brand);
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

.timeline-entry-body {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.timeline-entry-title {
  font-size: var(--text-body);
  font-weight: 600;
  line-height: 1.45;
  overflow-wrap: anywhere;
  transition: color var(--motion-fast) var(--ease-out);
}

.timeline-entry-matter {
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.timeline-entry-meta {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  text-align: right;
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

.timeline-arrow {
  color: var(--page2-muted);
  transition:
    color var(--motion-fast) var(--ease-out),
    transform var(--motion-fast) var(--ease-out);
}

.timeline-entry-link:hover .timeline-arrow {
  color: var(--page2-brand);
  transform: translateX(2px);
}

.timeline-alert {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-6);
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
  margin: 0;
  font-size: var(--text-small);
}

@media (max-width: 900px) {
  .timeline-day {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-2);
  }

  .timeline-day-head {
    flex-flow: row wrap;
    align-items: baseline;
    gap: var(--space-2) var(--space-3);
  }

  .timeline-relative {
    margin-top: 0;
  }
}

@media (max-width: 700px) {
  .timeline-heading {
    gap: var(--space-4);
  }

  .timeline-day {
    padding: var(--space-4);
  }

  .timeline-entry-link {
    grid-template-columns: auto minmax(0, 1fr);
    align-items: start;
  }

  .timeline-entry-meta {
    grid-column: 2;
    flex-flow: row wrap;
    align-items: center;
    justify-content: flex-start;
    gap: var(--space-2) var(--space-3);
    text-align: left;
  }

  .timeline-arrow {
    display: none;
  }
}
</style>
