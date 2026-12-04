<script setup lang="ts">
import { computed, nextTick, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElAlert, ElButton, ElCheckbox, ElEmpty, ElSkeleton, ElTag } from 'element-plus'
import { isMatterId } from '../../router/paths'
import AppIcon from '../../shared/ui/AppIcon.vue'
import MissingFactActions from '../facts/MissingFactActions.vue'
import type { Matter } from '../matters/types'
import { displayDate, normalizeMatterId, safeSourceUrl, statusLabel } from '../sources/presentation'
import { usePlanReview } from './usePlanReview'
import { blockingPlanGaps, canConfirmBasis, type Plan } from './contracts'
import { selfCheckLabel, selfCheckTone } from '../sources/selfCheck'

const props = defineProps<{ matterId: string; matter: Matter }>()
const emit = defineEmits<{ changed: [] }>()
const route = useRoute()
const router = useRouter()
const matterId = computed(() => normalizeMatterId(props.matterId))
const linkedPlanId = computed(() => {
  const value = route.query.plan
  if (value === undefined) return undefined
  return isMatterId(value) ? value.toLowerCase() : ''
})
const linkedItemId = computed(() => {
  const value = route.query.item
  if (value === undefined) return undefined
  return isMatterId(value) ? value.toLowerCase() : ''
})
const review = usePlanReview(() => emit('changed'))
const {
  plans,
  plan,
  tasks,
  selectedId,
  loading,
  submitting,
  error,
  taskError,
  decisionError,
  notice,
  reviewed,
  attempt,
  refreshRequired,
} = review
watch(
  [matterId, linkedPlanId],
  ([id, planId]) => {
    if (id) void review.load(id, planId)
    else review.reset()
  },
  { immediate: true },
)
const canDecide = computed(
  () =>
    plan.value?.status === 'pending' &&
    reviewed.value &&
    !loading.value &&
    !submitting.value &&
    !refreshRequired.value,
)
const items = computed(() => [...(plan.value?.items ?? [])].sort((a, b) => a.seq - b.seq))
const planGaps = computed(() => (plan.value ? blockingPlanGaps(plan.value) : []))
const taskByItemId = computed(() => new Map(tasks.value.map((task) => [task.plan_item_id, task])))
const planHeadings: Record<string, string> = {
  pending: '审阅候选计划',
  confirmed: '已确认计划',
  rejected: '已拒绝计划',
  expired: '已过期计划',
}
const planHeading = computed(() => planHeadings[plan.value?.status ?? ''] ?? '计划')
const planDescription = computed(() => {
  if (plan.value?.status === 'pending') return '核对范围、任务性质、时间与来源依据。'
  if (plan.value?.status === 'confirmed') return '查看计划条目、对应任务与原文依据。'
  return '查看计划条目、决定结果与来源依据。'
})
const planItemLabel = computed(() => (plan.value?.status === 'pending' ? '候选条目' : '计划条目'))
const staleBasis = computed(() => !!plan.value && !canConfirmBasis(plan.value))
const staleChangeLabels = {
  added: '新增事实',
  removed: '事实已停用',
  version_changed: '版本变化',
} as const
const staleFactLabels: Record<string, string> = {
  name: '姓名',
  gender: '性别',
  birth_date: '出生日期',
  school: '院校',
  major: '专业',
  enrollment_year: '入学年份',
  graduation_year: '毕业年份',
  political_status: '政治面貌',
  'gpa.rank': '成绩排名',
  'gpa.score': 'GPA',
  makeup_courses: '补考课程数',
  repeat_courses: '重修课程数',
  makeup_or_repeat_courses: '补考／重修课程数',
  non_graduation_year_credits_completed: '已修完除毕业年级外的应修学分',
  cert: '证书',
  comp: '竞赛',
  experience: '个人经历',
}
function staleFactLabel(fact: NonNullable<Plan['stale_facts']>[number]) {
  if (fact.title) return fact.title
  return staleFactLabels[fact.fact_key] ?? fact.fact_key
}
function reload() {
  if (matterId.value && !submitting.value) void review.load(matterId.value, linkedPlanId.value)
}
function selectVersion(planId: string) {
  void router.replace({ query: { plan: planId } })
}
function itemName(id: string) {
  return plan.value?.items.find((item) => item.id === id)?.title ?? `条目标识 ${id}`
}
function taskForItem(itemId: string) {
  return taskByItemId.value.get(itemId)
}
function isLinkedItem(itemId: string) {
  return linkedItemId.value === itemId
}
watch(
  [plan, linkedItemId],
  () => {
    const id = linkedItemId.value
    if (!id || !plan.value?.items.some((item) => item.id === id)) return
    void nextTick(() => {
      const target = document.getElementById(`plan-item-${id}`)
      target?.focus({ preventScroll: true })
      target?.scrollIntoView({ block: 'start', behavior: 'smooth' })
    })
  },
  { flush: 'post' },
)
</script>

<template>
  <section v-if="!matterId || matterId !== matter.id" class="card">
    <h2>事项标识无效</h2>
    <RouterLink to="/matters">返回事项工作台</RouterLink>
  </section>
  <div v-else class="business-module plan-page" data-testid="plan-page">
    <div class="page-heading">
      <div>
        <h2>{{ planHeading }}</h2>
        <p class="muted">{{ planDescription }}</p>
      </div>
    </div>
    <ElAlert
      v-if="plan?.status === 'pending'"
      type="info"
      :closable="false"
      title="候选计划等待你的决定。确认后创建个人任务；拒绝不会创建任务。"
    />
    <ElAlert v-if="notice" type="info" :closable="false" :title="notice" role="status" />
    <ElAlert
      v-if="decisionError && !plan"
      type="error"
      :closable="false"
      :title="decisionError"
      role="alert"
    />
    <div v-if="error" role="alert" class="read-error panel">
      <p>{{ error }}</p>
      <ElButton :disabled="submitting" @click="reload">重试读取</ElButton>
    </div>
    <div v-if="taskError" role="alert" class="read-error panel">
      <p>任务读取未完成：{{ taskError }}</p>
      <ElButton :disabled="submitting" @click="reload">重试读取任务</ElButton>
    </div>
    <ElSkeleton v-if="loading && !plan" :rows="6" animated class="panel loading-panel" />
    <section v-if="!loading && !error && !plans.length" class="panel loading-panel">
      <ElEmpty description="当前事项暂无候选计划"
        ><p class="muted">Agent 生成并保存候选计划后，可在此审阅。</p></ElEmpty
      >
    </section>
    <section v-if="plans.length" class="panel plan-summary">
      <div class="plan-summary-heading">
        <div v-if="plan" class="section-heading">
          <h2>计划 v{{ plan.version_no }}</h2>
          <ElTag type="info">{{ statusLabel('plan', plan.status) }}</ElTag>
        </div>
        <div class="plan-version-bar">
          <label for="plan-version">计划版本</label>
          <select
            id="plan-version"
            :value="selectedId"
            :disabled="submitting || loading"
            @change="selectVersion(($event.target as HTMLSelectElement).value)"
          >
            <option v-if="!selectedId" disabled value="">选择计划版本</option>
            <option v-for="entry in plans" :key="entry.id" :value="entry.id">
              v{{ entry.version_no }} · {{ statusLabel('plan', entry.status) }} ·
              {{ displayDate(entry.generated_at) }}
            </option>
          </select>
        </div>
      </div>
      <template v-if="plan">
        <p v-if="plan.status === 'pending'" class="plan-impact">
          本候选包含 {{ items.length }} 个条目。确认后创建个人任务；拒绝后保留原有任务。
          <a href="#plan-decision" class="secondary-link">前往计划决定</a>
        </p>
        <p class="muted">
          适用年度：{{ plan.matter.scope_year ?? '未填写' }} · 生成于
          {{ displayDate(plan.generated_at) }}
        </p>
        <p v-if="plan.status === 'expired'" class="error-text">
          计划已过期，请重新生成并审阅候选计划。
        </p>
        <RouterLink
          v-if="plan.status === 'expired' || staleBasis"
          :to="{ name: 'matter-sources', params: { matterId } }"
          class="button-link plan-regenerate"
          data-testid="plan-regenerate"
          >返回来源与条件重新分析 <AppIcon name="arrow-right" :size="14"
        /></RouterLink>
        <ElAlert
          v-if="plan.status === 'pending' && staleBasis"
          data-testid="plan-stale-basis"
          type="warning"
          :closable="false"
          title="个人信息依据已变化，此候选不能继续确认。请返回来源与条件重新分析，再审阅新候选；也可拒绝此候选。"
        />
        <ul v-if="plan.stale_facts?.length" class="muted">
          <li v-for="fact in plan.stale_facts" :key="`${fact.fact_key}:${fact.fact_id ?? ''}`">
            {{ staleFactLabel(fact) }}：生成时
            {{ fact.stored_version_no === null ? '未提供' : `v${fact.stored_version_no}` }}，当前
            {{ fact.current_version_no === null ? '未提供' : `v${fact.current_version_no}` }}（{{
              staleChangeLabels[fact.change]
            }}）
          </li>
        </ul>
        <section v-if="planGaps.length" class="evidence-block" data-testid="plan-gaps">
          <h3>计划级依据缺口</h3>
          <ul>
            <li v-for="(gap, index) in planGaps" :key="`${gap.gap_type}:${index}`">
              {{ gap.description }}{{ gap.locator ? `（${gap.locator}）` : '' }}
            </li>
          </ul>
          <p class="muted">确认时后端会校验这些缺口，未解决时不会创建任务。</p>
        </section>
        <p v-if="plan.decision" class="muted">
          决定：{{ statusLabel('plan', plan.decision.decision) }} ·
          {{ displayDate(plan.decision.decided_at) }}
        </p>
        <p v-if="plan.status === 'confirmed'" class="muted">
          该计划已确认，任务已写入阶段与任务。
          <RouterLink :to="{ name: 'matter-tasks', params: { matterId } }" class="secondary-link"
            >查看全部正式任务</RouterLink
          >
        </p>
        <p v-else-if="plan.status === 'rejected'" class="muted">该计划已拒绝，本次未创建任务。</p>
        <details>
          <summary>查看生成依据标识</summary>
          <p class="muted break-text">{{ plan.basis_version }}</p>
        </details>
      </template>
    </section>

    <div v-if="plan" class="plan-layout">
      <section class="panel plan-items">
        <h2>{{ planItemLabel }} · {{ items.length }} 项</h2>
        <ElEmpty v-if="!items.length" :description="`暂无${planItemLabel}`" />
        <article
          v-for="item in items"
          :id="`plan-item-${item.id}`"
          :key="item.id"
          class="requirement-card"
          :class="{ 'plan-item-focused': isLinkedItem(item.id) }"
          :tabindex="isLinkedItem(item.id) ? -1 : undefined"
        >
          <header class="section-heading plan-item-heading">
            <h3>{{ item.seq }}. {{ item.title }}</h3>
            <ElTag
              :type="item.obligation_nature === 'required' ? 'warning' : 'info'"
              effect="light"
              >{{ statusLabel('obligation', item.obligation_nature) }}</ElTag
            >
          </header>
          <p>{{ item.detail || '未提供补充说明' }}</p>
          <dl class="metadata-grid">
            <div>
              <dt>官方截止</dt>
              <dd>{{ displayDate(item.official_deadline_at || item.official_deadline_date) }}</dd>
            </div>
            <div>
              <dt>建议准备日</dt>
              <dd>{{ displayDate(item.suggested_date) }}</dd>
            </div>
            <div class="wide">
              <dt>前置条目</dt>
              <dd>
                {{
                  item.depends_on_item_ids.length
                    ? item.depends_on_item_ids.map(itemName).join('；')
                    : '无前置条目'
                }}
              </dd>
            </div>
            <div>
              <dt>完成证据</dt>
              <dd>{{ item.evidence_required ? '需要提供' : '未要求' }}</dd>
            </div>
            <div v-if="taskForItem(item.id)">
              <dt>正式任务</dt>
              <dd>
                {{ taskForItem(item.id)?.title }} ·
                {{ statusLabel('task', taskForItem(item.id)?.status ?? '') }}
                <span
                  v-if="taskForItem(item.id)?.completion_evidence"
                  class="muted plan-task-evidence"
                >
                  完成证据：{{ taskForItem(item.id)?.completion_evidence }}
                </span>
              </dd>
            </div>
            <div v-if="item.requirement">
              <dt>关联要求</dt>
              <dd>
                {{ item.requirement.label }} ·
                {{ statusLabel('extraction', item.requirement.extract_status) }}
              </dd>
            </div>
          </dl>
          <section
            v-if="item.requirement"
            class="evidence-block plan-item-check"
            data-testid="plan-item-self-check"
          >
            <h4>关联要求的自查结果</h4>
            <template v-if="item.requirement.self_check">
              <ElTag :type="selfCheckTone(item.requirement.self_check.conclusion)">{{
                selfCheckLabel(item.requirement.self_check.conclusion)
              }}</ElTag>
              <p>{{ item.requirement.self_check.reason }}</p>
              <p v-if="item.requirement.self_check.missing_fields.length" class="muted">
                待补充或核对：{{ item.requirement.self_check.missing_fields.join('、') }}
              </p>
              <MissingFactActions
                :fields="item.requirement.self_check.missing_fields"
                :label="item.requirement.label"
              />
              <ul v-if="item.requirement.self_check.gaps.length">
                <li v-for="(gap, index) in item.requirement.self_check.gaps" :key="index">
                  {{ gap.description }}{{ gap.locator ? `（${gap.locator}）` : '' }}
                </li>
              </ul>
            </template>
            <p v-else class="muted">尚无可读取的自查结果，请返回来源与条件核对。</p>
          </section>
          <p v-if="!item.sources.length" class="error-text">此条目未提供出处，采用前请核对依据。</p>
          <details v-if="item.sources.length" class="requirement-evidence">
            <summary>查看原文依据 · {{ item.sources.length }} 处</summary>
            <div
              v-for="(source, index) in item.sources"
              :key="`${source.snapshot_id}/${index}`"
              class="evidence-block"
            >
              <strong>{{ source.publisher }} · {{ source.locator }}</strong>
              <blockquote>{{ source.quote || '未提供引文，请查看原文。' }}</blockquote>
              <p>
                {{ statusLabel('lifecycle', source.source_status) }} · 快照 v{{
                  source.version_no
                }}
                · {{ source.is_current ? '当前版本' : '历史版本' }}
              </p>
              <p class="muted">获取于 {{ displayDate(source.fetched_at) }}</p>
              <a
                v-if="safeSourceUrl(source.url)"
                :href="safeSourceUrl(source.url)!"
                target="_blank"
                rel="noopener noreferrer"
                >打开原网页 <AppIcon name="external" :size="14"
              /></a>
              <p v-else class="error-text">来源链接不可打开</p>
            </div>
          </details>
        </article>
      </section>
      <section
        v-if="plan.status === 'pending'"
        id="plan-decision"
        class="panel decision-panel"
        aria-label="计划决定"
        tabindex="-1"
        data-testid="plan-decision"
        :data-plan-id="plan.id"
        :data-plan-status="plan.status"
      >
        <h2>你的决定</h2>
        <p v-if="decisionError" role="alert" class="error-text">{{ decisionError }}</p>
        <ElAlert
          v-if="attempt"
          type="warning"
          :closable="false"
          title="上次操作结果尚未确定。请重新读取状态，或使用原操作标识重试；当前不能改做相反决定。"
        />
        <p>确认采用后，系统会把候选条目创建为个人任务；对外提交仍需你自行完成。</p>
        <p v-if="staleBasis" class="error-text">
          个人信息依据已变化，确认入口已禁用。请返回来源与条件重新分析。
        </p>
        <ElCheckbox v-model="reviewed" :disabled="submitting || loading"
          >我已核对计划条目、官方截止与来源依据</ElCheckbox
        >
        <div class="decision-buttons">
          <ElButton
            v-if="attempt || refreshRequired"
            data-testid="plan-refresh"
            :loading="loading"
            :disabled="submitting"
            @click="reload"
            >重新读取状态</ElButton
          >
          <ElButton
            data-testid="plan-confirm"
            type="primary"
            :loading="submitting && (!attempt || attempt.action === 'confirm')"
            :disabled="!canDecide || staleBasis || (!!attempt && attempt.action !== 'confirm')"
            @click="review.decide('confirm')"
            >{{ attempt?.action === 'confirm' ? '重试确认' : '确认采用并创建任务' }}</ElButton
          >
          <ElButton
            data-testid="plan-reject"
            :loading="submitting && attempt?.action === 'reject'"
            :disabled="!canDecide || (!!attempt && attempt.action !== 'reject')"
            @click="review.decide('reject')"
            >{{ attempt?.action === 'reject' ? '重试拒绝' : '拒绝此候选计划' }}</ElButton
          >
        </div>
        <p v-if="refreshRequired" class="muted">请先重新读取计划，再作决定。</p>
      </section>
      <section v-if="plan.status === 'pending'" class="panel plan-source-check">
        <div>
          <h2>核对来源</h2>
          <p class="muted">采用前请回看通知原文，核对年度、适用对象及截止时间。</p>
        </div>
        <RouterLink :to="{ name: 'matter-sources', params: { matterId } }" class="secondary-link"
          >查看来源与条件 <AppIcon name="arrow-right" :size="14"
        /></RouterLink>
      </section>
    </div>
  </div>
</template>

<style scoped>
.plan-page .plan-layout {
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-5);
  margin-top: var(--space-5);
}

.plan-summary-heading,
.plan-source-check {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3) var(--space-4);
}

.plan-summary-heading {
  padding-bottom: var(--space-3);
  margin-bottom: var(--space-4);
  border-bottom: 1px solid var(--page2-line);
}

.plan-summary-heading .section-heading {
  align-items: center;
  justify-content: flex-start;
  gap: var(--space-2) var(--space-3);
}

.plan-summary-heading h2,
.plan-summary-heading .plan-version-bar,
.plan-source-check h2,
.plan-source-check p,
.plan-item-heading h3 {
  margin: 0;
}

.plan-summary-heading .plan-version-bar {
  min-width: 0;
  max-width: 100%;
  margin: 0;
}

.plan-summary-heading select {
  max-width: 100%;
}

.plan-items > h2 {
  margin-bottom: var(--space-2);
}

.plan-item-heading {
  align-items: baseline;
  justify-content: flex-start;
  gap: var(--space-1) var(--space-3);
  margin-bottom: var(--space-2);
}

.plan-items .requirement-card {
  padding: var(--space-5) 0;
}

.plan-items .requirement-card:first-of-type {
  border-top: 0;
}

.plan-items .requirement-card.plan-item-focused {
  padding-inline: var(--space-4);
  border: 1px solid var(--marker-line);
  border-radius: var(--radius-control);
  background: var(--marker);
}

.plan-task-evidence {
  display: block;
  margin-top: var(--space-1);
}

.plan-items .metadata-grid {
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 12rem), 1fr));
  gap: var(--space-3) var(--space-4);
  margin-block: var(--space-3);
}

.plan-items .metadata-grid .wide {
  grid-column: auto;
}

.plan-items .requirement-evidence {
  margin-top: var(--space-2);
  border-top: 1px solid var(--page2-line);
}

.plan-items .evidence-block {
  border: 1px solid var(--marker-line);
  border-radius: var(--radius-control);
  background: var(--marker);
}

.plan-item-check h4 {
  margin: 0 0 var(--space-2);
}

.plan-item-check p:last-child {
  margin-bottom: 0;
}

.plan-source-check p {
  margin-top: var(--space-1);
}

.decision-panel h2 {
  color: var(--page2-brand);
}

.decision-panel .el-checkbox {
  margin-block: var(--space-3) var(--space-2);
}
</style>
