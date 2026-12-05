import { computed, onUnmounted, ref, watch } from 'vue'
import { readWorkspaceOperation, workspaceStorageKey } from '../../shared/workspaceStorage'
import {
  analysisError,
  getAnalysis,
  isFactAccessRejectedStart,
  isMissingRun,
  startAnalysis,
} from './api'
import type { AnalysisFactAccess } from './api'
import { canStartAnotherRun, restoreAnalysisAttempt } from './contracts'
import type { AnalysisAttempt, AnalysisMode, AnalysisRequest, AnalysisRun } from './contracts'
import { canRecoverAnalysisAttempt, createAnalysisAttempt, recoverAnalysisAttempt } from './attempt'
import type { PreparedAnalysisAttempt } from './attempt'

export function useAnalysis(
  matterId: () => string,
  onRead: () => void,
  onSubmitted?: (attempt: PreparedAnalysisAttempt) => void,
) {
  const run = ref<AnalysisRun | null>(null)
  const attempt = ref<AnalysisAttempt | null>(null)
  const busy = ref(false)
  const checking = ref(false)
  const error = ref('')
  const storageReady = ref(true)
  const recoverable = computed(
    () => !busy.value && !checking.value && canRecoverAnalysisAttempt(attempt.value),
  )
  let generation = 0
  let controller: AbortController | undefined
  const storageKey = (id: string) => workspaceStorageKey(`analysis:${id}`)

  function save(value: AnalysisAttempt) {
    sessionStorage.setItem(storageKey(value.matterId), JSON.stringify(value))
    attempt.value = value
  }

  function remember(value: AnalysisAttempt) {
    attempt.value = value
    try {
      save(value)
    } catch {
      storageReady.value = false
      error.value = '运行状态已读取，但浏览器无法保存运行标识；请先核对已保存结果。'
    }
  }

  async function check() {
    const id = attempt.value?.runId
    if (!id || busy.value || checking.value) return
    const ticket = generation
    controller = new AbortController()
    checking.value = true
    error.value = ''
    try {
      const result = await getAnalysis(id, controller.signal)
      if (ticket !== generation) return
      run.value = result
      if (attempt.value) remember({ ...attempt.value, status: result.status })
      onRead()
    } catch (cause) {
      if (ticket !== generation) return
      if (isMissingRun(cause)) {
        run.value = null
        if (attempt.value) remember({ ...attempt.value, runId: null, status: '不可查询' })
        error.value =
          '上次运行已找不到，可能因服务重启或运行中断。请读取已保存结果，也可重新发起分析。'
      } else error.value = analysisError(cause)
    } finally {
      if (ticket === generation) checking.value = false
    }
  }

  async function submit(
    current: PreparedAnalysisAttempt,
    mode: AnalysisMode,
    factAccess: AnalysisFactAccess,
  ) {
    if (busy.value || checking.value) {
      error.value = '已有分析正在执行或查询，请等待当前操作结束。'
      return null
    }
    if (!storageReady.value) {
      error.value = '会话存储不可用，尚未发起分析，请先检查浏览器设置。'
      return null
    }
    if (
      mode === 'start' &&
      !canStartAnotherRun(
        run.value?.status ?? (attempt.value?.status === '不可查询' ? null : attempt.value?.status),
      )
    ) {
      error.value = `当前运行状态不允许再次发起：${run.value?.status ?? attempt.value?.status}`
      return null
    }
    const context = current.matterId
    const ticket = generation
    error.value = ''
    try {
      save(current)
    } catch {
      storageReady.value = false
      error.value = '浏览器无法保存运行标识，尚未发起分析。请检查会话存储设置。'
      return null
    }
    run.value = null
    busy.value = true
    controller = new AbortController()
    try {
      const request = startAnalysis(
        context,
        {
          ...current.request,
          operation_id: current.operationId,
          ...factAccess,
        },
        controller.signal,
        mode,
      )
      onSubmitted?.(current)
      const result = await request
      if (ticket !== generation) return null
      run.value = result
      remember({ ...current, runId: result.run_id, status: result.status })
      onRead()
      return result
    } catch (cause) {
      if (ticket === generation) {
        if (mode === 'start' && isFactAccessRejectedStart(cause))
          remember({ ...current, status: '未发起' })
        error.value = analysisError(cause)
      }
      return null
    } finally {
      if (ticket === generation) busy.value = false
    }
  }

  async function start(
    sourceId: string | null,
    request: AnalysisRequest,
    factAccess: AnalysisFactAccess,
  ) {
    try {
      return await submit(createAnalysisAttempt(matterId(), sourceId, request), 'start', factAccess)
    } catch (cause) {
      error.value = analysisError(cause)
      return null
    }
  }

  async function recover(
    sourceId: string | null,
    scopeYear: number | null,
    expectedMode: 'none' | 'standing',
  ) {
    try {
      return await submit(
        recoverAnalysisAttempt(attempt.value, matterId(), sourceId, scopeYear),
        'recover',
        { expected_fact_access_mode: expectedMode },
      )
    } catch (cause) {
      error.value = analysisError(cause)
      return null
    }
  }

  watch(
    matterId,
    (id) => {
      generation++
      controller?.abort()
      busy.value = false
      checking.value = false
      run.value = null
      attempt.value = null
      error.value = ''
      storageReady.value = true
      try {
        const value = readWorkspaceOperation(`analysis:${id}`, `offerpilot:analysis:${id}`, (raw) =>
          restoreAnalysisAttempt(raw, id),
        )
        if (!value) return
        attempt.value = value
        if (value.runId) void check()
        else if (value.status === null)
          error.value = value.request
            ? '上次分析请求结果尚未确认，可恢复上次分析，或先刷新已保存的来源和候选结果。'
            : '上次分析请求结果尚未确认，记录缺少恢复参数。请先核对已保存结果，再决定是否重新发起分析。'
        else if (value.status === '不可查询')
          error.value = '上次运行已不可查询，请读取已保存结果或重新发起分析。'
        else if (value.status === '未发起')
          error.value = '上次分析因事实访问授权未通过核对而尚未发起，请重新读取授权状态后重试。'
      } catch {
        storageReady.value = false
        error.value = '浏览器中的运行标识无法核验，当前仅可读取已保存的来源和候选。'
      }
    },
    { immediate: true },
  )
  onUnmounted(() => {
    generation++
    controller?.abort()
  })
  return { run, attempt, busy, checking, error, storageReady, recoverable, start, recover, check }
}
