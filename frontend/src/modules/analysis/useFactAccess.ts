import { onMounted, onUnmounted, ref } from 'vue'
import {
  cancelFactAccessGrant,
  createFactAccessGrant,
  factAccessError,
  readFactAccess,
  setFactAccess,
} from './factAccessApi'
import { sameDisclosure } from './factAccessContracts'
import type { FactAccessState } from './factAccessContracts'

export function useFactAccess() {
  const state = ref<FactAccessState | null>(null)
  const busy = ref(false)
  const error = ref('')
  const notice = ref('')
  let generation = 0
  let controller: AbortController | undefined

  async function readState(signal: AbortSignal, ticket: number) {
    const value = await readFactAccess(signal)
    if (ticket !== generation) return null
    state.value = value
    return value
  }

  function requireReview() {
    error.value = '授权状态或披露已变化，请核对当前内容后重新确认。'
  }

  async function refresh() {
    if (busy.value) return null
    const ticket = generation
    controller = new AbortController()
    busy.value = true
    error.value = ''
    notice.value = ''
    try {
      return await readState(controller.signal, ticket)
    } catch (cause) {
      if (ticket === generation) {
        state.value = null
        error.value = factAccessError(cause)
      }
      return null
    } finally {
      if (ticket === generation) busy.value = false
    }
  }

  async function checkForRun() {
    const previous = state.value
    if (!previous) return null
    const latest = await refresh()
    if (!latest) return null
    if (
      previous.enabled !== latest.enabled ||
      previous.consent?.consent_id !== latest.consent?.consent_id ||
      !sameDisclosure(previous.disclosure, latest.disclosure)
    ) {
      requireReview()
      return null
    }
    return latest.enabled ? 'standing' : 'none'
  }

  async function setEnabled(enabled: boolean) {
    const previous = state.value
    if (busy.value || !previous || previous.enabled === enabled) return false
    const ticket = generation
    controller = new AbortController()
    busy.value = true
    error.value = ''
    notice.value = ''
    let sent = false
    try {
      if (enabled) {
        const latest = await readState(controller.signal, ticket)
        if (!latest) return false
        if (latest.enabled || !sameDisclosure(previous.disclosure, latest.disclosure)) {
          requireReview()
          return false
        }
      }
      sent = true
      const {
        enabled: applied,
        disclosure,
        consent,
      } = await setFactAccess(enabled, controller.signal)
      if (ticket !== generation) return false
      if (applied !== enabled) throw new Error('服务端返回的开关状态与本次操作不一致。')
      state.value = { enabled: applied, disclosure, consent }
      if (enabled && !sameDisclosure(previous.disclosure, disclosure)) {
        error.value = '常驻授权已开启。服务端披露在提交期间变化，请核对当前内容，可关闭授权。'
        return false
      }
      notice.value = enabled
        ? '常驻授权已开启，覆盖本人全部事项与全部模型处理用途。'
        : '常驻授权已关闭；未使用的临时同意同时失效，已绑定的临时同意仍用于其运行。'
      return true
    } catch (cause) {
      if (ticket === generation) {
        state.value = null
        error.value = factAccessError(cause)
        if (sent) notice.value = '本次开关操作结果需重新读取核对。'
      }
      return false
    } finally {
      if (ticket === generation) busy.value = false
    }
  }

  async function createGrant(operationRef: string) {
    const previous = state.value
    if (busy.value || previous?.enabled !== false) return null
    const ticket = generation
    controller = new AbortController()
    busy.value = true
    error.value = ''
    notice.value = ''
    try {
      const latest = await readState(controller.signal, ticket)
      if (!latest) return null
      if (latest.enabled || !sameDisclosure(previous.disclosure, latest.disclosure)) {
        requireReview()
        return null
      }
      const grant = await createFactAccessGrant(operationRef, controller.signal)
      if (ticket !== generation) {
        await cancelGrant(grant.grant_id)
        return null
      }
      if (
        grant.scope_version !== latest.disclosure.scope_version ||
        grant.fact_categories.length !== latest.disclosure.fact_categories.length ||
        !latest.disclosure.fact_categories.every((category) =>
          grant.fact_categories.includes(category),
        )
      ) {
        await cancelGrant(grant.grant_id)
        throw new Error('临时同意的读取范围已变化，请重新读取授权状态后核对。')
      }
      return grant.grant_id
    } catch (cause) {
      if (ticket === generation) {
        state.value = null
        error.value = factAccessError(cause)
        notice.value = '未能取得本次临时同意，尚未发起分析。'
      }
      return null
    } finally {
      if (ticket === generation) busy.value = false
    }
  }

  async function cancelGrant(grantId: string) {
    const controller = new AbortController()
    try {
      await cancelFactAccessGrant(grantId, controller.signal)
    } catch {
      // The grant expires on its own; a used grant belongs to the started run.
    }
  }

  onMounted(() => {
    void refresh()
  })
  onUnmounted(() => {
    generation++
    controller?.abort()
  })

  return {
    state,
    busy,
    error,
    notice,
    refresh,
    checkForRun,
    setEnabled,
    createGrant,
    cancelGrant,
  }
}
