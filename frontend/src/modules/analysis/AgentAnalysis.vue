<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue'
import { ElButton, ElCheckbox } from 'element-plus'
import type { Matter } from '../matters/types'
import AppIcon from '../../shared/ui/AppIcon.vue'
import { safeSourceUrl } from '../sources/presentation'
import { canStartAnotherRun, runStatusText } from './contracts'
import { currentMatterKey } from '../matters/context'
import { missingNames } from '../sources/selfCheck'
import { analysisRecoveryBlockReason } from './attempt'
import { useFactAccess } from './useFactAccess'
import { factAccessModeLabel, sameDisclosure } from './factAccessContracts'
import { AnalysisNotStartedError, analysisTriggerBlockReason } from './trigger'
import type { AnalysisTrigger } from './trigger'

const props = defineProps<{
  matter: Matter
  source: {
    id: string
    url: string
    publisher: string
    scope: string | null
    scope_year: number
  } | null
  autoDiscoverable: boolean
  rankingSaving: boolean
  review?: boolean
  showReviewRun?: boolean
}>()
const emit = defineEmits<{ changed: [] }>()
const context = inject(currentMatterKey)
if (!context) throw new Error('Current matter is required')
const { analysis } = context
const { run, attempt, busy, checking, error, storageReady, recoverable } = analysis
const runErrorText = computed(() => {
  const failure = run.value?.error
  if (!failure) return ''
  if (
    failure.message.includes('persist_candidate_artifacts') &&
    failure.message.includes('[SQL:')
  ) {
    return '本次分析结果保存失败，请重新发起分析。'
  }
  return failure.message
})
const analysisState = computed(() => {
  if (busy.value) return 'running'
  if (checking.value) return 'checking'
  const status = run.value?.status ?? attempt.value?.status
  if (!status) return attempt.value ? 'unknown' : 'idle'
  if (status === '运行中') return 'running'
  if (status === '等待用户' || status === '等待确认') return 'waiting'
  if (status === '已完成') return 'success'
  if (status === '失败' || status === '已中断' || status === '已取消') return 'error'
  return 'idle'
})
const analysisStateLabel = computed(() => {
  if (busy.value) return '正在运行'
  if (checking.value) return '正在查询'
  return run.value?.status ?? attempt.value?.status ?? (attempt.value ? '结果待确认' : '尚未分析')
})
const factAccess = useFactAccess()
const factAccessEnabled = computed(() => factAccess.state.value?.enabled)
const temporaryFactAccess = ref(false)
watch(factAccess.state, (current, previous) => {
  if (
    current?.enabled !== false ||
    !previous ||
    !sameDisclosure(previous.disclosure, current.disclosure)
  )
    temporaryFactAccess.value = false
})
const canStart = computed(
  () =>
    !busy.value &&
    !checking.value &&
    storageReady.value &&
    props.source !== null &&
    safeSourceUrl(props.source.url) !== null &&
    props.matter.scope_year === props.source.scope_year &&
    canStartAnotherRun(
      run.value?.status ?? (attempt.value?.status === '不可查询' ? null : attempt.value?.status),
    ),
)
const canStartAuto = computed(
  () =>
    !busy.value &&
    !checking.value &&
    storageReady.value &&
    props.autoDiscoverable &&
    props.source === null &&
    props.matter.scope_year !== null &&
    canStartAnotherRun(
      run.value?.status ?? (attempt.value?.status === '不可查询' ? null : attempt.value?.status),
    ),
)
const commonBlockedReason = computed(() => {
  if (busy.value || checking.value) return '分析正在执行或查询，请等待当前操作结束。'
  if (factAccess.busy.value) return '正在处理事实访问授权，请等待当前操作结束。'
  if (factAccessEnabled.value === undefined) return '请先读取并核对事实访问授权状态。'
  if (!storageReady.value) return '浏览器无法保存运行标识，请先检查会话存储。'
  if (!props.source || !safeSourceUrl(props.source.url)) return '请先选择可分析的公开来源。'
  if (props.matter.scope_year !== props.source.scope_year) return '来源与事项的适用年度不一致。'
  if (!canStart.value) return '请先核对当前运行状态，再重新发起。'
  return ''
})
const blockedReason = computed(() =>
  analysisTriggerBlockReason(props.rankingSaving, commonBlockedReason.value, 'manual'),
)
const recheckBlockedReason = computed(() =>
  analysisTriggerBlockReason(props.rankingSaving, commonBlockedReason.value, 'saved-ranking'),
)
const autoBlockedReason = computed(() => {
  if (busy.value || checking.value) return '分析正在执行或查询，请等待当前操作结束。'
  if (factAccess.busy.value) return '正在处理事实访问授权，请等待当前操作结束。'
  if (factAccessEnabled.value === undefined) return '请先读取并核对事实访问授权状态。'
  if (!storageReady.value) return '浏览器无法保存运行标识，请先检查会话存储。'
  if (!props.autoDiscoverable) return '当前来源不支持自动查找分析。'
  if (props.source) return '已选择来源，请使用来源分析。'
  if (props.matter.scope_year === null) return '事项适用年度未填写，无法限定自动查找范围。'
  if (!canStartAuto.value) return '请先核对当前运行状态，再重新发起。'
  return ''
})
const currentBlockedReason = computed(() =>
  attempt.value
    ? attempt.value.sourceId === null
      ? autoBlockedReason.value
      : blockedReason.value
    : props.source === null && props.autoDiscoverable
      ? autoBlockedReason.value
      : blockedReason.value,
)
const recoveryBlockedReason = computed(
  () =>
    currentBlockedReason.value ||
    analysisRecoveryBlockReason(
      attempt.value,
      props.matter.id,
      props.source?.id ?? null,
      props.matter.scope_year,
    ),
)

async function startRun(trigger: AnalysisTrigger, expectedSourceId?: string, recovering = false) {
  function stop(reason: string): null {
    error.value = `尚未发起分析：${reason}`
    if (trigger === 'saved-ranking') throw new AnalysisNotStartedError(reason)
    return null
  }
  const source = props.source
  const reason = recovering
    ? recoveryBlockedReason.value
    : trigger === 'manual'
      ? blockedReason.value
      : recheckBlockedReason.value
  if (reason) return stop(reason)
  if (!source) return stop('当前没有选中的来源，请重新选择。')
  if (expectedSourceId && source.id !== expectedSourceId)
    return stop('保存期间选中的来源已变化，请核对后重新自查。')
  if (
    !recovering &&
    attempt.value &&
    attempt.value.status === null &&
    !window.confirm(
      '建议先在「核查」查看上次分析。继续会发起新分析，上次分析可能仍在执行。是否继续？',
    )
  )
    return stop('已取消再次发起，请先核对上次请求的已保存结果。')
  const url = safeSourceUrl(source.url)
  if (!url) return stop('来源链接不可分析，请重新选择。')
  const context = props.matter.id
  const scopeYear = source.scope_year
  const wantsTemporary = !recovering && temporaryFactAccess.value
  const expectedMode = await factAccess.checkForRun()
  if (!expectedMode) return stop(factAccess.error.value || '请先读取并核对事实访问授权状态。')
  if (props.matter.id !== context || props.matter.scope_year !== scopeYear)
    return stop('当前事项已变化，请核对后重新发起。')
  if (props.source?.id !== source.id) return stop('核对事实访问授权期间来源已变化，请重新选择。')
  if (recovering) return analysis.recover(source.id, scopeYear, expectedMode)

  let grantId: string | null = null
  if (expectedMode === 'none' && wantsTemporary) {
    grantId = await factAccess.createGrant(context)
    if (!grantId) return stop(factAccess.error.value || '未能申请本次事实读取授权，请重试。')
    if (props.matter.id !== context) {
      await factAccess.cancelGrant(grantId)
      return stop('当前事项已切换，原事项的自查未发起。')
    }
    if (props.source?.id !== source.id) {
      await factAccess.cancelGrant(grantId)
      return stop('申请事实读取授权期间来源已变化，请核对后重新自查。')
    }
  }
  const previousOperation = attempt.value?.operationId
  const result = await analysis.start(
    source.id,
    {
      source_urls: [url],
      publisher: source.publisher,
      scope_year: scopeYear,
      ...(source.scope ? { scope: source.scope } : {}),
    },
    grantId
      ? { expected_fact_access_mode: 'temporary', fact_access_grant_id: grantId }
      : { expected_fact_access_mode: expectedMode },
  )
  if (!result && grantId) await factAccess.cancelGrant(grantId)
  temporaryFactAccess.value = false
  if (
    !result &&
    props.matter.id === context &&
    (attempt.value?.operationId === previousOperation || attempt.value?.status === '未发起')
  )
    return stop(error.value || '分析入口未建立新请求，请核对运行状态后重试。')
  return result
}
async function startAuto(recovering = false) {
  function stop(reason: string): null {
    error.value = `尚未发起分析：${reason}`
    return null
  }
  const reason = recovering ? recoveryBlockedReason.value : autoBlockedReason.value
  if (reason) return stop(reason)
  if (
    !recovering &&
    attempt.value &&
    attempt.value.status === null &&
    !window.confirm(
      '建议先在「核查」查看上次分析。继续会发起新分析，上次分析可能仍在执行。是否继续？',
    )
  )
    return stop('已取消再次发起，请先核对上次请求的已保存结果。')
  const context = props.matter.id
  const scopeYear = props.matter.scope_year
  if (scopeYear === null) return stop('事项适用年度未填写，无法限定自动查找范围。')
  const wantsTemporary = !recovering && temporaryFactAccess.value
  const expectedMode = await factAccess.checkForRun()
  if (!expectedMode) return stop(factAccess.error.value || '请先读取并核对事实访问授权状态。')
  if (props.matter.id !== context || props.matter.scope_year !== scopeYear)
    return stop('当前事项已变化，请核对后重新发起。')
  if (props.source !== null) return stop('核对事实访问授权期间已选择来源，请改用来源分析。')
  if (recovering) return analysis.recover(null, scopeYear, expectedMode)

  let grantId: string | null = null
  if (expectedMode === 'none' && wantsTemporary) {
    grantId = await factAccess.createGrant(context)
    if (!grantId) return stop(factAccess.error.value || '未能申请本次事实读取授权，请重试。')
    if (props.matter.id !== context || props.matter.scope_year !== scopeYear) {
      await factAccess.cancelGrant(grantId)
      return stop('当前事项已切换，原事项的自查未发起。')
    }
    if (props.source !== null) {
      await factAccess.cancelGrant(grantId)
      return stop('申请事实读取授权期间已选择来源，请核对后重新发起。')
    }
  }
  const previousOperation = attempt.value?.operationId
  const result = await analysis.start(
    null,
    {
      source_urls: [],
      auto_discover: true,
      publisher: '官方公开来源',
      scope_year: scopeYear,
    },
    grantId
      ? { expected_fact_access_mode: 'temporary', fact_access_grant_id: grantId }
      : { expected_fact_access_mode: expectedMode },
  )
  if (!result && grantId) await factAccess.cancelGrant(grantId)
  temporaryFactAccess.value = false
  if (
    !result &&
    props.matter.id === context &&
    (attempt.value?.operationId === previousOperation || attempt.value?.status === '未发起')
  )
    return stop(error.value || '分析入口未建立新请求，请核对运行状态后重试。')
  return result
}
function start() {
  return startRun('manual')
}
function recover() {
  if (attempt.value?.sourceId === null) return startAuto(true)
  return startRun('manual', undefined, true)
}
function startAfterRanking(sourceId: string) {
  return startRun('saved-ranking', sourceId)
}
defineExpose({
  start,
  startAfterRanking,
  recheckBlockedReason,
  busy: computed(() => busy.value || checking.value || factAccess.busy.value),
  blockedReason,
})
</script>

<template>
  <section
    class="analysis-panel"
    data-testid="analysis-panel"
    :aria-busy="busy || checking"
    :data-state="analysisState"
  >
    <header class="analysis-head">
      <div class="analysis-intro">
        <h2>{{ review ? '本次分析' : '分析公开来源' }}</h2>
        <p v-if="!review && source" class="analysis-source">
          <span class="analysis-source-name">{{ source.publisher }}</span>
          <span>开始后重新读取该公开网页，提取要求并生成候选计划。</span>
        </p>
        <p v-else-if="!review && autoDiscoverable" class="muted">
          尚未选择来源。可直接自动查找官方通知并分析，或先读取、选择来源。
        </p>
        <p v-else-if="!review" class="muted">请先读取公开通知，或在关联来源中选择要分析的来源。</p>
      </div>
      <span v-if="!review || showReviewRun" class="run-state" :data-state="analysisState">
        <span class="status-dot" aria-hidden="true"></span>
        {{ analysisStateLabel }}
      </span>
    </header>
    <component
      :is="review ? 'details' : 'div'"
      class="analysis-controls"
      :open="review && recoverable ? true : undefined"
    >
      <summary v-if="review">分析选项与授权</summary>
      <p class="analysis-caveat">
        自查使用你已保存的个人信息，未保存的排名输入不参与自查。分析本身不创建正式任务。
      </p>
      <div class="fact-access-summary" data-testid="fact-access">
        <p class="fact-access-summary-text">
          <strong>模型读取个人事实</strong>
          <span
            v-if="factAccess.state.value?.consent"
            class="fact-access-status"
            data-testid="fact-access-active"
          >
            常驻授权已开启
          </span>
          <span v-else class="fact-access-status">
            {{
              factAccessEnabled === undefined
                ? '状态待确认'
                : temporaryFactAccess
                  ? '已选择仅本次'
                  : '未允许'
            }}
          </span>
        </p>
        <div class="fact-access-summary-actions">
          <button
            v-if="!factAccess.state.value"
            type="button"
            class="fact-access-retry"
            :disabled="factAccess.busy.value"
            @click="factAccess.refresh"
          >
            重新读取
          </button>
          <RouterLink class="fact-access-manage" to="/settings">在设置中管理</RouterLink>
        </div>
      </div>
      <div v-if="factAccessEnabled === false" class="fact-access-temporary">
        <ElCheckbox
          v-model="temporaryFactAccess"
          data-testid="fact-access-temporary"
          :disabled="factAccess.busy.value || busy || checking"
        >
          开始新分析时允许模型读取个人事实（仅本次）
        </ElCheckbox>
        <p class="muted">
          勾选后会在开始分析时申请一份临时同意，绑定本次运行，用完失效，不改变常驻开关。
        </p>
      </div>
      <p
        v-if="factAccess.error.value"
        role="alert"
        class="error-text"
        data-testid="fact-access-error"
      >
        {{ factAccess.error.value }}
      </p>
      <p v-if="factAccess.notice.value" role="status" data-testid="fact-access-notice">
        {{ factAccess.notice.value }}
      </p>
      <p v-if="recoverable" class="muted" data-testid="analysis-recovery-notice">
        上次分析结果尚未确认。恢复会使用上次分析的请求参数，并核对已有结果；原运行已失败、取消或中断时，后端会重新执行。
        恢复不使用临时授权。需要单次授权或补录排名后重新自查时，请开始新的分析。
      </p>
      <div class="analysis-actions">
        <ElButton
          v-if="recoverable"
          type="primary"
          data-testid="analysis-recover"
          :disabled="Boolean(recoveryBlockedReason)"
          :loading="busy"
          @click="recover()"
          >恢复上次分析</ElButton
        >
        <ElButton
          v-if="source"
          :type="recoverable ? undefined : 'primary'"
          data-testid="analysis-start"
          :disabled="Boolean(blockedReason)"
          :loading="busy"
          @click="start()"
        >
          {{ recoverable ? '开始新的分析' : attempt ? '重新发起分析' : '开始分析' }}
        </ElButton>
        <ElButton
          v-if="!source && autoDiscoverable"
          type="primary"
          data-testid="analysis-auto-discover"
          :disabled="Boolean(autoBlockedReason)"
          :loading="busy"
          @click="startAuto(false)"
        >
          自动查找来源并分析
        </ElButton>
      </div>
      <p
        v-if="
          recoverable &&
          recoveryBlockedReason &&
          recoveryBlockedReason !== blockedReason &&
          !busy &&
          !checking
        "
        class="muted analysis-note"
      >
        {{ recoveryBlockedReason }}
      </p>
      <p v-if="currentBlockedReason && !busy && !checking" class="muted analysis-note">
        {{ currentBlockedReason }}
      </p>
    </component>
    <div v-if="showReviewRun && attempt && !busy" class="analysis-actions">
      <ElButton
        v-if="attempt.runId"
        data-testid="analysis-status-refresh"
        :disabled="checking"
        :loading="checking"
        @click="analysis.check"
        >查询运行状态</ElButton
      >
      <ElButton data-testid="analysis-results-refresh" @click="emit('changed')"
        >刷新已保存结果</ElButton
      >
      <RouterLink
        v-if="!run?.persisted_plan_id"
        :to="{ name: 'matter-plan', params: { matterId: matter.id }, query: { history: '1' } }"
        class="plan-link"
        >查看已保存计划 <AppIcon name="arrow-right" :size="15" />
      </RouterLink>
    </div>
    <p v-if="showReviewRun && busy" role="status" class="analysis-note">
      正在读取公告、比对条件并生成候选计划。完成后会在此显示需要核对的内容。
    </p>
    <p v-if="error" class="error-text" role="alert" data-testid="analysis-error">{{ error }}</p>
    <section
      v-if="showReviewRun && run"
      class="run-result"
      data-testid="analysis-result"
      :data-run-id="run.run_id"
      :data-run-status="run.status"
      :data-source-id="attempt?.sourceId ?? ''"
      :data-auto-discover="attempt?.request?.auto_discover ?? false"
    >
      <div class="run-result-head">
        <h3>分析结果</h3>
        <span class="run-result-state" :data-state="analysisState">{{ run.status }}</span>
      </div>
      <p role="status" class="run-summary">{{ runStatusText(run) }}</p>
      <dl class="run-facts">
        <div>
          <dt>个人事实访问</dt>
          <dd data-testid="analysis-fact-access">
            {{ factAccessModeLabel(run.fact_access_mode) }}
          </dd>
        </div>
        <div v-if="run.persisted_plan_id">
          <dt>候选计划</dt>
          <dd>已保存</dd>
        </div>
      </dl>
      <p v-if="runErrorText" class="error-text">{{ runErrorText }}</p>
      <p v-if="run.error?.missing_fields.length" class="muted">
        待补充或核对：{{ missingNames(run.error) }}
      </p>
    </section>
  </section>
</template>

<style scoped>
.analysis-panel {
  padding: var(--space-6);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
  background: var(--surface);
  container: analysis-panel / inline-size;
}

.analysis-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3) var(--space-4);
}

.analysis-intro {
  min-width: 0;
}

.analysis-intro h2 {
  margin-bottom: 6px;
  font-size: 1.125rem;
}

.analysis-source {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 0;
  color: var(--page2-muted);
  font-size: var(--text-label);
}

.analysis-source-name {
  color: var(--page2-ink);
  font-weight: 600;
}

.run-state {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 7px;
  padding: 5px 12px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-pill);
  background: var(--surface-muted);
  color: var(--page2-muted);
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.02em;
  white-space: nowrap;
}

.run-state .status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.run-state[data-state='running'] {
  border-color: var(--review-line);
  background: var(--page2-lavender);
  color: var(--page2-brand);
}

.run-state[data-state='running'] .status-dot {
  animation: pulse 1.6s ease-in-out infinite;
}

.run-state[data-state='waiting'] {
  border-color: var(--warning-line);
  background: var(--warning-bg);
  color: var(--warning-ink);
}

.run-state[data-state='success'] {
  border-color: var(--success-line);
  background: var(--success-bg);
  color: var(--success-ink);
}

.run-state[data-state='error'] {
  border-color: var(--danger-line);
  background: var(--danger-bg);
  color: var(--danger-ink);
}

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }

  50% {
    opacity: 0.35;
  }
}

.analysis-controls > summary {
  margin-top: var(--space-3);
  color: var(--page2-brand);
  cursor: pointer;
}

.analysis-caveat {
  max-width: 68ch;
  margin: 10px 0 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.fact-access-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2) var(--space-4);
  margin-block: var(--space-4);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--review-line);
  border-radius: var(--radius-control);
  background: var(--page2-lavender);
  line-height: 1.5;
}

.fact-access-summary-text {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-1) var(--space-3);
  margin: 0;
}

.fact-access-summary-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.fact-access-manage,
.fact-access-retry {
  color: var(--page2-brand);
  font-size: var(--text-label);
  font-weight: 600;
  white-space: nowrap;
}

.fact-access-retry {
  padding: 0;
  border: 0;
  background: none;
  cursor: pointer;
  font-family: inherit;
}

.fact-access-retry:disabled {
  color: var(--page2-muted);
  cursor: default;
}

.fact-access-status {
  color: var(--page2-muted);
  font-size: var(--text-label);
}

.fact-access-temporary {
  display: grid;
  max-width: 70ch;
  gap: 4px;
  margin-block: 0 var(--space-4);
}

.fact-access-temporary .muted {
  margin: 0;
}

.analysis-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-top: var(--space-4);
}

.plan-link {
  display: inline-flex;
  min-height: 40px;
  align-items: center;
  gap: 6px;
  padding-inline: 4px;
  color: var(--page2-brand);
  font-size: var(--text-label);
  font-weight: 600;
}

.plan-link:hover {
  text-decoration: underline;
}

.analysis-note {
  max-width: 68ch;
  margin: 10px 0 0;
  font-size: var(--text-small);
}

.error-text {
  color: var(--danger-ink);
}

.run-result {
  margin-top: var(--space-6);
  padding-top: var(--space-5);
  border-top: 1px solid var(--page2-line);
}

.run-result-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2) var(--space-3);
}

.run-result-head h3 {
  margin: 0;
}

.run-result-state {
  padding: 3px 10px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-pill);
  color: var(--page2-muted);
  font-family: var(--font-mono);
  font-size: 11px;
}

.run-result-state[data-state='success'] {
  border-color: var(--success-line);
  color: var(--success-ink);
}

.run-result-state[data-state='waiting'] {
  border-color: var(--warning-line);
  color: var(--warning-ink);
}

.run-result-state[data-state='error'] {
  border-color: var(--danger-line);
  color: var(--danger-ink);
}

.run-summary {
  margin: 10px 0 0;
  font-size: var(--text-label);
}

.run-facts {
  display: grid;
  gap: 0;
  margin: var(--space-4) 0 0;
}

.run-facts > div {
  display: flex;
  justify-content: space-between;
  gap: var(--space-4);
  padding-block: 8px;
  border-top: 1px solid var(--page2-line);
}

.run-facts dt {
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.run-facts dd {
  margin: 0;
  font-size: var(--text-small);
  font-weight: 600;
}

@media (prefers-reduced-motion: reduce) {
  .run-state[data-state='running'] .status-dot {
    animation: none;
  }
}
</style>
