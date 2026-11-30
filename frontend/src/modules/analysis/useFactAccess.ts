import { onMounted, onUnmounted, ref } from 'vue'
import {
  cancelFactAccessGrant,
  createFactAccessGrant,
  factAccessError,
  readFactAccess,
  setFactAccess,
} from './factAccessApi'
import type { FactAccessState } from './factAccessContracts'

export function useFactAccess() {
  const state = ref<FactAccessState | null>(null)
  const busy = ref(false)
  const error = ref('')
  const notice = ref('')
  let generation = 0
  let controller: AbortController | undefined

  async function refresh() {
    if (busy.value) return null
    const ticket = generation
    controller = new AbortController()
    busy.value = true
    error.value = ''
    notice.value = ''
    try {
      const value = await readFactAccess(controller.signal)
      if (ticket !== generation) return null
      state.value = value
      return value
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

  async function setEnabled(enabled: boolean) {
    if (busy.value) return false
    const ticket = generation
    controller = new AbortController()
    busy.value = true
    error.value = ''
    notice.value = ''
    try {
      const result = await setFactAccess(enabled, controller.signal)
      if (ticket !== generation) return false
      state.value = {
        enabled: result.enabled,
        disclosure: result.disclosure,
        consent: result.consent,
      }
      notice.value = enabled
        ? '常驻授权已开启，覆盖本人全部事项与全部模型处理用途。'
        : '常驻授权已关闭，后续操作不再读取个人事实；未使用的临时同意同时失效。'
      return true
    } catch (cause) {
      if (ticket === generation) {
        error.value = factAccessError(cause)
        notice.value = '本次开关操作结果需重新读取核对。'
      }
      return false
    } finally {
      if (ticket === generation) busy.value = false
    }
  }

  async function createGrant(operationRef: string) {
    if (busy.value) return null
    const ticket = generation
    controller = new AbortController()
    busy.value = true
    error.value = ''
    notice.value = ''
    try {
      const grant = await createFactAccessGrant(operationRef, controller.signal)
      if (ticket !== generation) return null
      return grant.grant_id
    } catch (cause) {
      if (ticket === generation) {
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
    setEnabled,
    createGrant,
    cancelGrant,
  }
}
