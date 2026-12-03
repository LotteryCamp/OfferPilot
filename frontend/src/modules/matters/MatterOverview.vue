<script setup lang="ts">
import { computed, inject } from 'vue'
import { matterPath } from '../../router/paths'
import { currentMatterKey } from './context'
import { matterYearLabel, planStatusLabels } from './types'

const context = inject(currentMatterKey)
if (!context) throw new Error('Current matter is required')
const { matter } = context
const scopeEntries = computed(() => Object.entries(matter.value?.scope_attrs ?? {}))
const scopeLabels = new Map([
  ['school', '学校'],
  ['college', '学院'],
  ['program', '专业'],
  ['degree', '学位类型'],
])
const degreeLabels = new Map([
  ['academic', '学术学位'],
  ['professional', '专业学位'],
])
</script>

<template>
  <div class="matter-overview">
    <div class="card overview-summary">
      <section class="overview-next" :role="matter ? undefined : 'status'">
        <header>
          <h2>{{ matter ? '核对适用范围' : '当前事项尚未读取' }}</h2>
          <p v-if="matter">核对官方通知的适用范围和要求，再确认候选计划。</p>
          <p v-else>事项服务尚未连接。适用范围、关键节点和工作区状态暂无法读取。</p>
        </header>
        <dl v-if="scopeEntries.length" class="overview-range">
          <div v-for="[name, value] in scopeEntries" :key="name">
            <dt>{{ scopeLabels.get(name) ?? name }}</dt>
            <dd>
              {{
                typeof value === 'string'
                  ? ((name === 'degree' ? degreeLabels.get(value) : undefined) ?? value)
                  : JSON.stringify(value)
              }}
            </dd>
          </div>
        </dl>
        <p v-else-if="matter">当前事项暂无详细的适用范围，请对照官方来源核对。</p>
        <RouterLink v-if="matter" class="button-link" :to="matterPath(matter.id, 'sources')">
          查看来源与条件
        </RouterLink>
      </section>

      <section class="overview-milestones">
        <h2>关键节点</h2>
        <p class="overview-year">
          {{ matter ? matterYearLabel(matter.scope_year) : '适用年度暂未读取' }}
        </p>
        <p v-if="matter">官方截止时间请以适用通知为准。</p>
      </section>
    </div>

    <section class="card overview-state">
      <h2>工作区当前状态</h2>
      <div class="overview-records">
        <section class="overview-record">
          <div class="overview-record-heading">
            <h3>候选计划</h3>
            <p class="overview-status" :data-status="matter?.latest_plan?.status">
              {{
                matter?.latest_plan
                  ? planStatusLabels[matter.latest_plan.status]
                  : matter
                    ? '未生成'
                    : '未读取'
              }}
            </p>
          </div>
          <p v-if="matter?.latest_plan" class="muted">
            当前版本 v{{ matter.latest_plan.version_no }}
          </p>
          <p v-else-if="matter" class="muted">本人确认候选计划后生成正式任务。</p>
          <RouterLink v-if="matter" class="overview-link" :to="matterPath(matter.id, 'plan')">
            进入计划审阅
          </RouterLink>
        </section>

        <section class="overview-record">
          <div class="overview-record-heading">
            <h3>阶段与任务</h3>
            <p class="overview-status">
              {{ matter ? `${matter.tasks.done} / ${matter.tasks.total} 项已完成` : '未读取' }}
            </p>
          </div>
          <p v-if="matter" class="muted">待完成 {{ matter.tasks.open }} 项</p>
          <RouterLink v-if="matter" class="overview-link" :to="matterPath(matter.id, 'tasks')">
            查看正式任务
          </RouterLink>
        </section>

        <section class="overview-record">
          <div class="overview-record-heading">
            <h3>来源处理与 Agent 运行</h3>
            <p class="overview-status">暂不可查</p>
          </div>
          <p v-if="matter" class="muted">当前事项详情暂未提供来源处理和运行进度。</p>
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
  padding: 0;
  border-color: var(--review-line);
  background: var(--page2-lavender);
}

.overview-next {
  display: grid;
  justify-items: start;
  gap: var(--space-4);
  min-width: 0;
  padding: var(--panel-inset);
}

.overview-next h2,
.overview-milestones h2 {
  margin-bottom: var(--space-1);
}

.overview-next p {
  max-width: 65ch;
  color: var(--page2-brand);
}

.overview-range {
  display: grid;
  gap: var(--space-2) var(--space-6);
  width: 100%;
  margin: 0;
}

.overview-range > div {
  display: grid;
  grid-template-columns: minmax(0, 5em) minmax(0, 1fr);
  align-items: baseline;
  gap: var(--space-2);
  padding-top: var(--space-2);
  border-top: 1px solid var(--review-line);
}

.overview-range dt,
.overview-range dd {
  overflow-wrap: anywhere;
}

.overview-range dt {
  color: var(--page2-brand);
  font-size: var(--text-label);
}

.overview-range dd {
  margin: 0;
}

.overview-milestones {
  align-content: start;
  display: grid;
  gap: var(--space-1);
  min-width: 0;
  margin: 0 var(--panel-inset) var(--panel-inset);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--context-line);
  border-radius: var(--radius-control);
  background: var(--context-bg);
  color: var(--context-ink);
}

.overview-milestones h2 {
  font-size: 1rem;
}

.overview-year {
  font-size: var(--text-section);
  font-weight: 700;
}

.overview-records {
  display: grid;
  min-width: 0;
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
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}

.overview-status[data-status='pending'] {
  background: var(--warning-bg);
  color: var(--warning-ink);
}

.overview-status[data-status='expired'] {
  background: var(--danger-bg);
  color: var(--danger-ink);
}

.overview-link {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  margin-top: auto;
  font-size: var(--text-label);
  font-weight: 650;
  text-decoration: underline;
  text-underline-offset: 0.2em;
}

@container matter-overview (min-width: 44rem) {
  .overview-summary {
    grid-template-columns: minmax(0, 1fr) minmax(0, 15rem);
  }

  .overview-milestones {
    margin: 0;
    padding: var(--panel-inset);
    border: 0;
    border-inline-start: 1px solid var(--context-line);
    border-radius: 0 var(--radius-panel) var(--radius-panel) 0;
  }

  .overview-records {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    border-top: 1px solid var(--page2-line);
  }

  .overview-record {
    padding: var(--space-4) var(--space-4) 0;
    border-top: 0;
  }

  .overview-record + .overview-record {
    border-inline-start: 1px solid var(--page2-line);
  }

  .overview-record-heading {
    flex-direction: column;
    align-items: flex-start;
  }

  .overview-record:first-child {
    padding-inline-start: 0;
  }

  .overview-record:last-child {
    padding-inline-end: 0;
  }
}

@container matter-overview (min-width: 53rem) {
  .overview-range {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
