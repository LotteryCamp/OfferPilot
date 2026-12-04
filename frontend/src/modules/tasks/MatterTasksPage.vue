<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ElButton, ElDialog, ElEmpty, ElInput, ElMessageBox, ElTag } from 'element-plus'
import AppIcon from '../../shared/ui/AppIcon.vue'
import StatePanel from '../../shared/ui/StatePanel.vue'
import type { Matter } from '../matters/types'
import { useMatterRead } from '../matters/useMatterRead'
import { getTasks, planError } from '../plans/api'
import type { Task } from '../plans/contracts'
import { displayDate, normalizeMatterId, safeSourceUrl, statusLabel } from '../sources/presentation'
import { restoreTask, taskError, updateTaskStatus } from './api'
import {
  blockedReason,
  canCancelTask,
  canCompleteTask,
  canRestoreTask,
  canStartTask,
  taskTagType,
  type TaskAction,
  type TaskStatusAction,
} from './status'

const props = defineProps<{ matterId: string; matter: Readonly<Matter> }>()
const emit = defineEmits<{ changed: [] }>()

const matterId = computed(() => {
  const id = normalizeMatterId(props.matterId)
  return id === props.matter.id ? id : ''
})
const {
  data: tasks,
  loading,
  error,
  reload,
} = useMatterRead(matterId, (id, signal) => {
  if (!id) throw new Error('任务与当前事项不一致，已停止展示。')
  return getTasks(id, signal)
})
const tasksById = computed(() => new Map(tasks.value?.map((task) => [task.id, task])))
const filter = ref<'all' | 'done' | 'unfinished'>('all')
const filters = [
  { value: 'all', label: '全部' },
  { value: 'done', label: '已完成' },
  { value: 'unfinished', label: '未完成' },
] as const
const visibleTasks = computed(() =>
  (tasks.value ?? []).filter((task) =>
    filter.value === 'all'
      ? true
      : filter.value === 'done'
        ? task.status === 'done'
        : task.status !== 'done' && task.status !== 'cancelled',
  ),
)
const statusCounts = computed(() => {
  const counts = new Map<string, number>()
  for (const task of tasks.value ?? []) counts.set(task.status, (counts.get(task.status) ?? 0) + 1)
  return [...counts].map(([status, count]) => ({ status, count }))
})

async function focusDependency(id: string) {
  filter.value = 'all'
  await nextTick()
  const target = document.getElementById(`task-${id}`)
  target?.focus()
  target?.scrollIntoView({ block: 'start', behavior: 'smooth' })
}

const updating = ref<{ id: string; action: TaskAction } | null>(null)
const actionError = ref('')
const completionTask = ref<Task | null>(null)
const completionEvidence = ref('')
const completionError = ref('')
const completionOpen = computed({
  get: () => completionTask.value !== null,
  set: (open: boolean) => {
    if (!open) completionTask.value = null
  },
})

async function transition(
  task: Task,
  status: TaskStatusAction,
  evidence?: string,
): Promise<string | null> {
  if (updating.value) return '正在处理其他任务，请稍候。'
  updating.value = { id: task.id, action: status }
  try {
    const next = await updateTaskStatus(matterId.value, task.id, status, evidence)
    tasks.value = next
    emit('changed')
    return null
  } catch (cause) {
    return taskError(cause)
  } finally {
    updating.value = null
  }
}

async function startTask(task: Task) {
  actionError.value = ''
  const failure = await transition(task, 'in_progress')
  if (failure) actionError.value = failure
}

async function cancelTask(task: Task) {
  try {
    await ElMessageBox.confirm(
      '取消后下游任务会保持受阻，可在需要时恢复该任务。确定取消该任务吗？',
      '取消任务',
      {
        confirmButtonText: '确定取消',
        cancelButtonText: '保留任务',
        type: 'warning',
      },
    )
  } catch {
    return
  }
  actionError.value = ''
  const failure = await transition(task, 'cancelled')
  if (failure) actionError.value = failure
}

async function restoreCancelledTask(task: Task) {
  if (updating.value) return
  actionError.value = ''
  updating.value = { id: task.id, action: 'restore' }
  try {
    tasks.value = await restoreTask(matterId.value, task.id)
    emit('changed')
  } catch (cause) {
    actionError.value = taskError(cause)
  } finally {
    updating.value = null
  }
}

function openComplete(task: Task) {
  completionTask.value = task
  completionEvidence.value = ''
  completionError.value = ''
  actionError.value = ''
}

async function submitComplete() {
  const task = completionTask.value
  if (!task) return
  const evidence = completionEvidence.value.trim()
  if (!evidence) {
    completionError.value = '请填写完成证据。'
    return
  }
  completionError.value = ''
  const failure = await transition(task, 'done', evidence)
  if (failure) completionError.value = failure
  else completionTask.value = null
}
</script>

<template>
  <StatePanel v-if="!matterId" kind="unavailable" title="当前事项尚未核实" />
  <div v-else class="business-module tasks-page" data-testid="tasks-page">
    <header class="page-heading">
      <div>
        <h2>阶段与任务</h2>
        <p class="muted">查看已确认计划生成的正式任务、期限与前置关系。</p>
      </div>
    </header>

    <StatePanel
      v-if="error"
      kind="error"
      title="无法读取正式任务"
      :description="planError(error)"
      retry
      @retry="reload"
    />
    <StatePanel v-else-if="loading && !tasks" kind="loading" title="正在读取正式任务" />
    <StatePanel
      v-else-if="!tasks?.length"
      kind="empty"
      title="当前事项暂无正式任务"
      description="确认采用候选计划后，生成的任务会出现在这里。"
    />
    <div v-else class="tasks-layout" :aria-busy="loading">
      <section class="panel task-list" data-testid="task-list">
        <div class="section-heading">
          <h2>任务清单 · {{ tasks.length }} 项</h2>
          <span class="muted">当前显示 {{ visibleTasks.length }} 项</span>
        </div>
        <div class="module-actions filter-bar" aria-label="任务状态筛选">
          <ElButton
            v-for="entry in filters"
            :key="entry.value"
            :type="filter === entry.value ? 'primary' : undefined"
            :aria-pressed="filter === entry.value"
            @click="filter = entry.value"
            >{{ entry.label }}</ElButton
          >
        </div>
        <p v-if="actionError" role="alert" class="error-text task-action-error">
          {{ actionError }}
        </p>
        <ElEmpty v-if="!visibleTasks.length" description="此筛选下暂无任务" :image-size="72" />
        <article
          v-for="task in visibleTasks"
          :id="`task-${task.id}`"
          :key="task.id"
          class="task-card"
          data-testid="task-item"
          :data-task-id="task.id"
          :data-plan-id="task.plan_id"
          tabindex="-1"
        >
          <div class="section-heading">
            <h3>{{ task.title }}</h3>
            <ElTag :type="taskTagType(task.status)">{{ statusLabel('task', task.status) }}</ElTag>
          </div>
          <p v-if="task.status === 'blocked'" class="task-hint">
            {{ blockedReason(task, tasksById) }}
          </p>
          <dl class="metadata-grid">
            <div>
              <dt>官方截止</dt>
              <dd>{{ displayDate(task.official_deadline_at ?? task.official_deadline_date) }}</dd>
            </div>
            <div>
              <dt>建议准备日</dt>
              <dd>{{ displayDate(task.suggested_date) }}</dd>
            </div>
            <div>
              <dt>计划来源</dt>
              <dd>
                <RouterLink
                  :to="{
                    name: 'matter-plan',
                    params: { matterId },
                    query: { plan: task.plan_id, item: task.plan_item_id },
                  }"
                  class="secondary-link"
                >
                  查看计划依据
                </RouterLink>
              </dd>
            </div>
            <div class="wide">
              <dt>前置任务</dt>
              <dd v-if="!task.depends_on.length">无前置任务</dd>
              <dd v-else>
                <ul class="task-dependencies">
                  <li v-for="dependencyId in task.depends_on" :key="dependencyId">
                    <a
                      v-if="tasksById.has(dependencyId)"
                      :href="`#task-${dependencyId}`"
                      data-testid="task-dependency"
                      :data-task-id="dependencyId"
                      @click.prevent="focusDependency(dependencyId)"
                    >
                      {{ tasksById.get(dependencyId)?.title }}
                    </a>
                    <span v-else class="muted" data-testid="task-dependency-missing">
                      当前事项未返回该前置任务，请重新读取核对。
                    </span>
                    <span
                      v-if="tasksById.has(dependencyId)"
                      class="task-dependency-status"
                      :data-status="tasksById.get(dependencyId)?.status"
                    >
                      {{ statusLabel('task', tasksById.get(dependencyId)?.status ?? '') }}
                    </span>
                  </li>
                </ul>
              </dd>
            </div>
          </dl>
          <p v-if="task.completion_evidence" class="completion-evidence">
            <strong>完成证据</strong>
            {{ task.completion_evidence }}
          </p>
          <details v-if="task.sources.length">
            <summary>查看来源依据</summary>
            <div
              v-for="source in task.sources"
              :key="`${source.snapshot_id}/${source.locator}`"
              class="evidence-block"
            >
              <strong
                >{{ source.publisher }} · {{ source.locator }} · 快照 v{{
                  source.version_no
                }}</strong
              >
              <blockquote v-if="source.quote">{{ source.quote }}</blockquote>
              <a
                v-if="safeSourceUrl(source.url)"
                :href="safeSourceUrl(source.url)!"
                target="_blank"
                rel="noopener noreferrer"
                >打开原网页 <AppIcon name="external" :size="14"
              /></a>
            </div>
          </details>
          <div
            v-if="
              canStartTask(task) ||
              canCompleteTask(task) ||
              canCancelTask(task) ||
              canRestoreTask(task)
            "
            class="task-actions"
          >
            <ElButton
              v-if="canStartTask(task)"
              type="primary"
              :loading="updating?.id === task.id && updating.action === 'in_progress'"
              :disabled="Boolean(updating)"
              @click="startTask(task)"
              >开始任务</ElButton
            >
            <ElButton
              v-if="canCompleteTask(task)"
              type="primary"
              :loading="updating?.id === task.id && updating.action === 'done'"
              :disabled="Boolean(updating)"
              @click="openComplete(task)"
              >完成任务</ElButton
            >
            <ElButton
              v-if="canCancelTask(task)"
              :loading="updating?.id === task.id && updating.action === 'cancelled'"
              :disabled="Boolean(updating)"
              @click="cancelTask(task)"
              >取消任务</ElButton
            >
            <ElButton
              v-if="canRestoreTask(task)"
              :loading="updating?.id === task.id && updating.action === 'restore'"
              :disabled="Boolean(updating)"
              @click="restoreCancelledTask(task)"
              >恢复任务</ElButton
            >
          </div>
        </article>
      </section>
      <aside class="source-content task-overview">
        <section class="panel decision-panel">
          <h2>任务状态</h2>
          <p class="muted">共 {{ tasks.length }} 项正式任务，执行状态以最近读取结果为准。</p>
          <dl class="task-status-counts">
            <div v-for="entry in statusCounts" :key="entry.status">
              <dt>{{ statusLabel('task', entry.status) }}</dt>
              <dd>{{ entry.count }} 项</dd>
            </div>
          </dl>
        </section>
      </aside>
    </div>

    <ElDialog
      v-model="completionOpen"
      title="完成任务"
      width="min(480px, 92vw)"
      @closed="completionError = ''"
    >
      <p class="muted completion-target">{{ completionTask?.title }}</p>
      <ElInput
        v-model="completionEvidence"
        type="textarea"
        :rows="4"
        maxlength="2000"
        show-word-limit
        placeholder="记录实际完成结果、提交回执或可核对的位置"
      />
      <p v-if="completionError" role="alert" class="error-text completion-error">
        {{ completionError }}
      </p>
      <template #footer>
        <ElButton :disabled="Boolean(updating)" @click="completionOpen = false">保留任务</ElButton>
        <ElButton
          type="primary"
          :loading="updating?.action === 'done'"
          :disabled="Boolean(updating)"
          @click="submitComplete"
          >确认完成</ElButton
        >
      </template>
    </ElDialog>
  </div>
</template>

<style scoped>
.task-list {
  display: grid;
  gap: 0;
}

.task-list > .section-heading {
  margin-bottom: var(--space-2);
}

.task-card {
  padding: var(--space-5) 0;
  border-top: 1px solid var(--page2-line);
  scroll-margin-top: 80px;
}

.task-card:first-of-type {
  border-top: 0;
}

.task-card:target {
  outline: 2px solid var(--page2-brand);
  outline-offset: 2px;
}

.task-card h3 {
  overflow-wrap: anywhere;
}

.task-card .section-heading {
  margin-bottom: var(--space-2);
}

.task-dependencies {
  margin: 0;
  padding-inline-start: 1.25rem;
}

.task-dependencies a {
  color: var(--page2-brand);
}

.task-card details {
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px solid var(--page2-line);
}

.filter-bar {
  margin-bottom: var(--space-2);
}

.task-hint {
  margin: 0 0 var(--space-3);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--warning-line);
  border-radius: var(--radius-control);
  background: var(--warning-bg);
  color: var(--warning-ink);
  font-size: var(--text-small);
  line-height: 1.55;
}

.task-dependency-status {
  margin-left: var(--space-2);
  color: var(--page2-muted);
  font-size: var(--text-micro);
  font-weight: 600;
  white-space: nowrap;
}

.task-dependency-status[data-status='ready'],
.task-dependency-status[data-status='done'] {
  color: var(--success-ink);
}

.task-dependency-status[data-status='in_progress'] {
  color: var(--detail-ink);
}

.task-dependency-status[data-status='blocked'],
.task-dependency-status[data-status='cancelled'] {
  color: var(--danger-ink);
}

.completion-evidence {
  margin: var(--space-3) 0 0;
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface-muted);
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.completion-evidence strong {
  display: block;
  margin-bottom: 2px;
  color: var(--page2-ink);
  font-size: var(--text-micro);
}

.task-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-4);
}

.task-actions .el-button + .el-button {
  margin-left: 0;
}

.task-action-error {
  margin: 0 0 var(--space-3);
}

.completion-target {
  margin: 0 0 var(--space-3);
}

.completion-error {
  margin: var(--space-2) 0 0;
}
</style>
