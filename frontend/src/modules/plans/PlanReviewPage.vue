<script setup lang="ts">
import { computed, inject, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElAlert, ElButton, ElCheckbox, ElDialog, ElEmpty, ElSkeleton, ElTag } from 'element-plus'
import { isMatterId } from '../../router/paths'
import AppIcon from '../../shared/ui/AppIcon.vue'
import ItemPager from '../../shared/ui/ItemPager.vue'
import AgentAnalysis from '../analysis/AgentAnalysis.vue'
import { AnalysisNotStartedError } from '../analysis/trigger'
import { currentMatterKey } from '../matters/context'
import { useMatterRead } from '../matters/useMatterRead'
import { readFailure, readSources } from '../sources/api'
import RankingSupplement from '../sources/RankingSupplement.vue'
import RequirementList from '../sources/RequirementList.vue'
import type { Snapshot } from '../sources/contracts'
import type { Matter } from '../matters/types'
import { displayDate, normalizeMatterId, safeSourceUrl, statusLabel } from '../sources/presentation'
import { usePlanReview } from './usePlanReview'
import { blockingPlanGaps, canConfirmBasis, type Plan } from './contracts'

const props = defineProps<{ matterId: string; matter: Matter }>()
const emit = defineEmits<{ changed: [] }>()
const route = useRoute()
const router = useRouter()
const context = inject(currentMatterKey)
if (!context) throw new Error('Current matter is required')
const { analysis } = context
const { attempt: analysisAttempt, run, busy: analysisBusy, checking } = analysis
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
const operationId = computed(() => route.query.analysis)
const activeAttempt = computed(() =>
  linkedPlanId.value === undefined &&
  route.query.history !== '1' &&
  operationId.value === analysisAttempt.value?.operationId
    ? analysisAttempt.value
    : null,
)
const currentRun = computed(() => (activeAttempt.value ? run.value : null))
const targetPlanId = computed(
  () => linkedPlanId.value ?? currentRun.value?.persisted_plan_id ?? undefined,
)
const loadPlan = computed(() => operationId.value === undefined || Boolean(targetPlanId.value))
const review = usePlanReview(() => emit('changed'))
const {
  plans,
  plan,
  selectedId,
  loading,
  submitting,
  error,
  decisionError,
  notice,
  reviewed,
  attempt,
  refreshRequired,
} = review
watch(
  [matterId, targetPlanId, loadPlan, operationId],
  ([id, planId, canLoad]) => {
    if (id && canLoad) void review.load(id, planId)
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
    !analysisBusy.value &&
    !rankingPanel.value?.writing &&
    !refreshRequired.value,
)
const items = computed(() => [...(plan.value?.items ?? [])].sort((a, b) => a.seq - b.seq))
const confirmed = computed(() => plan.value?.status === 'confirmed')
const linkedItem = computed(() => items.value.find((item) => item.id === linkedItemId.value))
const itemIndex = ref(0)
const itemOnPage = computed(() => {
  if (linkedItemId.value || confirmed.value) return linkedItem.value ? [linkedItem.value] : []
  return items.value.slice(itemIndex.value, itemIndex.value + 1)
})
const gapIndex = ref(0)
const planGaps = computed(() => {
  const current = plan.value
  const gaps = current
    ? current.status === 'confirmed'
      ? [
          ...blockingPlanGaps(current),
          ...current.gaps.filter((gap) => gap.gap_type === 'citation_unverified'),
        ]
      : current.gaps
    : (currentRun.value?.gaps ?? []).map((gap) => ({ ...gap, locator: null }))
  return [...new Map(gaps.map((gap) => [JSON.stringify(gap), gap])).values()]
})
const currentGap = computed(() => planGaps.value[gapIndex.value])
const gapLabels: Record<string, string> = {
  missing_basis: '补查官方文件',
  missing_attachment: '补查官方附件',
  missing_personal_fact: '补充个人信息或材料',
  repost_only: '查找官方原文',
  expired_source: '核对时间',
  scope_unclear: '核对适用范围',
  ambiguous_clause: '核对条款',
  read_failed: '核对来源',
  citation_unverified: '核对原文',
}
watch(
  () => plan.value?.id,
  () => {
    gapIndex.value = 0
    itemIndex.value = 0
  },
)
watch(
  () => planGaps.value.length,
  (count) => {
    gapIndex.value = Math.min(gapIndex.value, Math.max(0, count - 1))
  },
)
const planHeadings: Record<string, string> = {
  pending: '核查 · 审阅候选计划',
  confirmed: '核查 · 已确认计划',
  rejected: '核查 · 已拒绝计划',
  expired: '核查 · 已过期计划',
}
const planHeading = computed(() => planHeadings[plan.value?.status ?? ''] ?? '核查')
const planDescription = computed(() => {
  if (plan.value?.status === 'pending') return '核对范围、任务性质、时间与来源依据。'
  if (confirmed.value && planGaps.value.length)
    return '在这里回看仍需核对的条款，具体待办在「阶段与任务」处理。'
  if (confirmed.value) return '在「阶段与任务」查看和处理待办。'
  return '在这里比对公告要求和个人条件，确认后再生成待办。'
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
  return staleFactLabels[fact.fact_key] ?? '个人事实库中的相关信息'
}
const sourceRead = useMatterRead(
  computed(() => matterId.value ?? ''),
  readSources,
)
const sources = computed(() => sourceRead.data.value ?? [])
const relevantIds = computed(
  () =>
    new Set(
      currentRun.value?.persisted_requirement_ids ??
        items.value.flatMap((item) => (item.requirement ? [item.requirement.id] : [])),
    ),
)
const reviewSnapshots = computed(() =>
  sources.value.flatMap((source) =>
    source.snapshots.flatMap((snapshot): Snapshot[] => {
      const requirements = snapshot.requirements.filter((rule) => relevantIds.value.has(rule.id))
      return requirements.length ? [{ ...snapshot, requirements }] : []
    }),
  ),
)
const availableSnapshots = computed(
  () =>
    new Set(
      sources.value.flatMap((source) =>
        source.snapshots.map((snapshot) => `${source.id}/${snapshot.id}`),
      ),
    ),
)
const checkCount = computed(() =>
  reviewSnapshots.value.reduce((count, snapshot) => count + snapshot.requirements.length, 0),
)
const attentionCount = computed(() =>
  reviewSnapshots.value.reduce(
    (count, snapshot) =>
      count +
      snapshot.requirements.filter((rule) => rule.self_check?.conclusion !== 'matched').length,
    0,
  ),
)
const selectedSnapshotId = ref('')
const checkSnapshot = computed(
  () =>
    reviewSnapshots.value.find((snapshot) => snapshot.id === selectedSnapshotId.value) ??
    reviewSnapshots.value[0],
)
const analysisSource = computed(() => {
  if (activeAttempt.value?.sourceId === null && analysis.recoverable.value) return null
  const sourceId = activeAttempt.value?.sourceId ?? checkSnapshot.value?.source_id
  return sources.value.find((source) => source.id === sourceId) ?? null
})
const rankingPanel = ref<InstanceType<typeof RankingSupplement> | null>(null)
const analysisPanel = ref<InstanceType<typeof AgentAnalysis> | null>(null)
const selfCheckOpen = ref(false)
const rankingDetails = ref<HTMLDetailsElement | null>(null)
const rankingSummary = ref<HTMLElement | null>(null)

watch(
  () => currentRun.value?.run_id,
  (id) => {
    selectedSnapshotId.value = ''
    gapIndex.value = 0
    if (id) void sourceRead.reload()
  },
)
watch(operationId, () => {
  selfCheckOpen.value = false
})

function reload() {
  if (matterId.value && loadPlan.value && !submitting.value)
    void review.load(matterId.value, targetPlanId.value)
}
function reloadReview() {
  reload()
  void sourceRead.reload()
}
function sourceName(snapshot: Snapshot) {
  return (
    snapshot.title ||
    sources.value.find((source) => source.id === snapshot.source_id)?.publisher ||
    '关联公告'
  )
}
function openEvidence(sourceId: string, snapshotId: string, locator?: string) {
  selfCheckOpen.value = false
  void router.push({
    name: 'matter-sources',
    params: { matterId: matterId.value },
    query: { source: sourceId, snapshot: snapshotId, locator },
  })
}
function closeRanking() {
  if (rankingDetails.value) rankingDetails.value.open = false
  rankingSummary.value?.focus()
}
async function recheckRanking(sourceId: string | null) {
  if (!sourceId || analysisSource.value?.id !== sourceId || !analysisPanel.value)
    throw new AnalysisNotStartedError('请先选定可分析的公告，再重新自查。')
  return analysisPanel.value.startAfterRanking(sourceId)
}
async function confirmPlan() {
  const result = await review.decide('confirm')
  if (result?.status === 'confirmed' && route.name === 'matter-plan')
    await router.push({ name: 'matter-tasks', params: { matterId: matterId.value } })
}
function goToDecision() {
  const decision = document.getElementById('plan-decision')
  decision?.focus({ preventScroll: true })
  decision?.scrollIntoView({ block: 'start', behavior: 'smooth' })
}
function selectVersion(planId: string) {
  void router.replace({ query: { plan: planId } })
}
function itemName(id: string) {
  return plan.value?.items.find((item) => item.id === id)?.title ?? `条目标识 ${id}`
}
function isLinkedItem(itemId: string) {
  return linkedItemId.value === itemId
}
watch(
  [items, linkedItemId],
  ([entries, id]) => {
    const index = entries.findIndex((item) => item.id === id)
    if (!id || index < 0) {
      itemIndex.value = Math.min(itemIndex.value, Math.max(0, entries.length - 1))
      return
    }
    itemIndex.value = index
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
      <ElButton v-if="plan?.status === 'pending'" @click="goToDecision">前往确认</ElButton>
    </div>
    <section v-if="currentGap && !linkedItemId" class="plan-gap-reader" data-testid="plan-gaps">
      <header class="section-heading">
        <h3>需要继续核对的内容</h3>
        <span class="muted">{{ planGaps.length }} 项</span>
      </header>
      <ItemPager v-model="gapIndex" :total="planGaps.length" label="翻阅待核对内容" />
      <article class="plan-gap-content" data-testid="plan-gap-item">
        <ElTag type="warning" effect="plain">{{
          gapLabels[currentGap.gap_type] ?? '待核对'
        }}</ElTag>
        <p>{{ currentGap.description }}</p>
        <p v-if="currentGap.locator" class="muted plan-gap-location">
          原文位置 · {{ currentGap.locator }}
        </p>
      </article>
    </section>
    <AgentAnalysis
      v-if="activeAttempt || (operationId === undefined && !linkedItemId && !confirmed)"
      ref="analysisPanel"
      :matter="matter"
      :source="analysisSource"
      :auto-discoverable="activeAttempt?.sourceId === null"
      :ranking-saving="rankingPanel?.writing ?? false"
      :show-review-run="Boolean(activeAttempt)"
      review
      @changed="reloadReview"
    />
    <ElAlert
      v-if="operationId !== undefined && !activeAttempt && !targetPlanId"
      type="info"
      :closable="false"
      title="当前会话找不到这次分析的运行记录。"
    >
      <RouterLink
        :to="{ name: 'matter-plan', params: { matterId }, query: { history: '1' } }"
        class="secondary-link"
      >
        查看已保存计划
      </RouterLink>
    </ElAlert>
    <section v-if="!confirmed && !linkedItemId && (currentRun || plan)" class="panel review-checks">
      <div class="section-heading">
        <div>
          <h2>资格条件自查</h2>
          <p v-if="checkCount" class="muted">
            {{ checkCount }} 条要求 · {{ attentionCount }} 条需要补充或核对
          </p>
          <p
            v-else-if="
              !analysisBusy && !checking && !sourceRead.loading.value && !sourceRead.error.value
            "
            class="muted"
          >
            这次分析暂无已保存的条件自查。
          </p>
        </div>
        <ElButton v-if="checkSnapshot" @click="selfCheckOpen = true">逐条核查</ElButton>
      </div>
      <p v-if="sourceRead.error.value" role="alert" class="error-text">
        {{ readFailure(sourceRead.error.value).message }}
        <ElButton text @click="sourceRead.reload">重新读取</ElButton>
      </p>
      <ElDialog
        v-if="checkSnapshot"
        v-model="selfCheckOpen"
        title="逐条核查资格条件"
        width="min(760px, 94vw)"
        destroy-on-close
      >
        <div v-if="reviewSnapshots.length > 1" class="version-bar">
          <label for="review-snapshot">公告与版本</label>
          <select id="review-snapshot" v-model="selectedSnapshotId">
            <option v-if="!selectedSnapshotId" value="">默认公告</option>
            <option v-for="snapshot in reviewSnapshots" :key="snapshot.id" :value="snapshot.id">
              {{ sourceName(snapshot) }} · v{{ snapshot.version_no }}
            </option>
          </select>
        </div>
        <RequirementList
          :snapshot="checkSnapshot"
          :available-snapshots="availableSnapshots"
          :ranking-confirmed-at="rankingPanel?.saved?.confirmed_at"
          :ranking-version="rankingPanel?.saved?.version_no"
          single-review
          @open-evidence="openEvidence"
        />
      </ElDialog>
    </section>
    <details
      v-if="!confirmed && !linkedItemId && (operationId === undefined || activeAttempt)"
      ref="rankingDetails"
      class="panel review-ranking"
      data-testid="ranking-disclosure"
    >
      <summary ref="rankingSummary" data-testid="ranking-open">补充本人排名信息</summary>
      <RankingSupplement
        ref="rankingPanel"
        :matter-id="matterId"
        :source-id="analysisSource?.id ?? null"
        :analysis-busy="analysisPanel?.busy ?? false"
        :recheck-unavailable="
          analysisPanel?.recheckBlockedReason ?? '请先在「来源与条件」选择公告并发起分析。'
        "
        :recheck="recheckRanking"
        @changed="reloadReview"
        @close="closeRanking"
      />
    </details>
    <ElAlert
      v-if="plan?.status === 'pending'"
      type="info"
      :closable="false"
      title="确认后将候选安排和仍需补充的内容加入个人任务。"
    />
    <ElAlert
      v-if="notice && !confirmed"
      type="info"
      :closable="false"
      :title="notice"
      role="status"
    />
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
    <ElSkeleton v-if="loading && !plan" :rows="6" animated class="panel loading-panel" />
    <section
      v-if="operationId === undefined && !loading && !error && !plans.length"
      class="panel loading-panel"
    >
      <ElEmpty description="当前事项暂无核查结果">
        <RouterLink :to="{ name: 'matter-sources', params: { matterId } }" class="secondary-link">
          前往来源与条件
        </RouterLink>
      </ElEmpty>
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
          v-if="plan.status === 'expired' || (plan.status === 'pending' && staleBasis)"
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
          title="个人信息已有更新。采用时，旧计划的安排会先加入待核对清单。"
        />
        <ul v-if="plan.status === 'pending' && plan.stale_facts?.length" class="muted">
          <li v-for="fact in plan.stale_facts" :key="`${fact.fact_key}:${fact.fact_id ?? ''}`">
            {{ staleFactLabel(fact) }}：生成时
            {{ fact.stored_version_no === null ? '未提供' : `v${fact.stored_version_no}` }}，当前
            {{ fact.current_version_no === null ? '未提供' : `v${fact.current_version_no}` }}（{{
              staleChangeLabels[fact.change]
            }}）
          </li>
        </ul>
        <p v-if="plan.decision" class="muted">
          决定：{{ statusLabel('plan', plan.decision.decision) }} ·
          {{ displayDate(plan.decision.decided_at) }}
        </p>
        <p v-if="confirmed" class="confirmed-actions">
          <span role="status">本计划已生成 {{ plan.tasks.length }} 项个人任务。</span>
          <RouterLink :to="{ name: 'matter-tasks', params: { matterId } }" class="secondary-link"
            >查看全部正式任务</RouterLink
          >
        </p>
        <p v-else-if="plan.status === 'rejected'" class="muted">该计划已拒绝，本次未创建任务。</p>
        <details v-if="!confirmed">
          <summary>查看生成依据标识</summary>
          <p class="muted break-text">{{ plan.basis_version }}</p>
        </details>
      </template>
    </section>

    <div v-if="plan && (!confirmed || linkedItem)" class="plan-layout">
      <component
        :is="linkedItemId ? 'section' : 'details'"
        v-if="!confirmed || linkedItem"
        :key="plan.id"
        class="panel plan-items"
      >
        <summary v-if="!linkedItemId">预览拟创建的任务（{{ items.length }} 项）</summary>
        <h2 v-if="linkedItemId">任务依据</h2>
        <ElEmpty v-if="!items.length" :description="`暂无${planItemLabel}`" />
        <ItemPager
          v-if="!linkedItemId"
          v-model="itemIndex"
          :total="items.length"
          label="翻阅计划条目"
        />
        <article
          v-for="item in itemOnPage"
          :id="`plan-item-${item.id}`"
          :key="item.id"
          class="requirement-card"
          :class="{ 'plan-item-focused': isLinkedItem(item.id) }"
          :tabindex="isLinkedItem(item.id) ? -1 : undefined"
        >
          <header class="section-heading plan-item-heading">
            <h3>{{ confirmed ? item.title : `${item.seq}. ${item.title}` }}</h3>
            <ElTag
              v-if="!confirmed"
              :type="item.obligation_nature === 'required' ? 'warning' : 'info'"
              effect="light"
              >{{ statusLabel('obligation', item.obligation_nature) }}</ElTag
            >
          </header>
          <p v-if="!confirmed">{{ item.detail || '未提供补充说明' }}</p>
          <dl v-if="!confirmed || item.requirement" class="metadata-grid">
            <template v-if="!confirmed">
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
            </template>
            <div v-if="item.requirement" class="plan-original">
              <dt>关联要求</dt>
              <dd>
                <span class="original-clause">{{ item.requirement.label }}</span>
                <span class="muted">
                  · {{ statusLabel('extraction', item.requirement.extract_status) }}</span
                >
              </dd>
            </div>
          </dl>
          <p v-if="!item.sources.length" class="muted">此条目未保存引用出处。</p>
          <details v-if="item.sources.length" :open="confirmed" class="requirement-evidence">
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
      </component>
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
        <p>采用后可在「阶段与任务」查看个人待办，包括后续要补充的资料和要核对的安排。</p>
        <ElCheckbox v-model="reviewed" :disabled="submitting || loading"
          >我已查看原文与适用范围，同意将未解决的内容列入待办</ElCheckbox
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
            :disabled="!canDecide || (!!attempt && attempt.action !== 'confirm')"
            @click="confirmPlan"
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
.original-clause,
.requirement-evidence blockquote {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.plan-page :is(.plan-summary, .plan-items, .decision-panel) {
  padding: clamp(16px, 2.2vw, 30px);
}

.plan-page :is(.page-heading p, .plan-summary, .plan-items, .decision-panel, .plan-source-check) {
  font-size: 1rem;
  line-height: 1.68;
}

.plan-gap-reader {
  display: grid;
  gap: var(--space-2);
  margin-block: var(--space-5);
  padding: clamp(14px, 2vw, 22px);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
  background: var(--surface-muted);
}

.plan-gap-reader h3 {
  margin: 0;
  font-size: 1.125rem;
}

.plan-gap-content {
  min-width: 0;
  padding: var(--space-4);
  border: 1px solid var(--marker-line);
  border-inline-start: 3px solid var(--warning-line);
  border-radius: var(--radius-control);
  background: var(--surface);
}

.plan-gap-content p {
  margin: var(--space-3) 0 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.plan-gap-location {
  font-size: 0.9375rem;
}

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

.review-checks .section-heading {
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-3);
}

.review-checks p,
.review-ranking :deep(.ranking-supplement) {
  margin-block: var(--space-2) 0;
}

.review-ranking summary,
.plan-items > summary {
  color: var(--page2-brand);
  cursor: pointer;
  font-weight: 600;
}

.plan-items > h2 {
  margin-bottom: var(--space-3);
}

.plan-item-heading {
  align-items: baseline;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}

.plan-items .plan-item-heading h3 {
  font-size: clamp(1.125rem, 1.55vw, 1.375rem);
  line-height: 1.45;
}

.plan-items .requirement-card {
  margin-top: var(--space-3);
  padding: clamp(16px, 2vw, 26px);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
  background: var(--surface-muted);
}

.plan-items .requirement-card.plan-item-focused {
  padding-inline: var(--space-4);
  border: 1px solid var(--marker-line);
  border-radius: var(--radius-control);
  background: var(--marker);
}

.confirmed-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2) var(--space-4);
}

.plan-items .metadata-grid {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr));
  gap: var(--space-4) var(--space-5);
  margin-block: var(--space-4);
}

.plan-items :is(.metadata-grid dt, .metadata-grid dd, .evidence-block) {
  font-size: 1rem;
}

.plan-items .metadata-grid .wide {
  grid-column: auto;
}

.plan-original {
  grid-column: 1 / -1;
}

.plan-items .requirement-evidence {
  margin-top: var(--space-4);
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

.plan-page .decision-buttons .el-button {
  min-height: 44px;
  font-size: 0.9375rem;
}
</style>
