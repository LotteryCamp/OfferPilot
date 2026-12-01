import { SessionSyncError } from '../../shared/sessionCoordination'

const key = 'offerpilot:auth-tab-state'
type AuthTabState = 'signed-in' | 'logout-pending'

export function readAuthTabState(): AuthTabState | null {
  try {
    const state = sessionStorage.getItem(key)
    return state === 'signed-in' || state === 'logout-pending' ? state : null
  } catch {
    throw new SessionSyncError('无法保存会话状态，请检查浏览器的站点存储设置。')
  }
}

export function writeAuthTabState(state: AuthTabState | null) {
  try {
    if (state === null) sessionStorage.removeItem(key)
    else sessionStorage.setItem(key, state)
  } catch {
    throw new SessionSyncError('无法保存会话状态，请检查浏览器的站点存储设置。')
  }
}
