import { defineStore } from 'pinia'
import { ref } from 'vue'
import { cancelWorkspaceRequests, setWorkspaceSessionRevision } from '../../shared/http'
import {
  changeSession,
  isCurrentSessionRevision,
  onSessionRevisionChanged,
  readSessionRevision,
  waitForStableSession,
} from '../../shared/sessionCoordination'
import { setWorkspaceStorageOwner } from '../../shared/workspaceStorage'
import { useSourcesStore } from '../sources/store'
import {
  authFailure,
  loginAccount,
  logoutAccount,
  readAccount,
  registerAccount,
  removeAvatar as deleteAccountAvatar,
  updateAccount,
  uploadAvatar as submitAvatar,
  type AuthProblem,
} from './api'
import type {
  Account,
  AuthenticatedAccount,
  LoginInput,
  RegisterInput,
  Session,
  UpdateAccountInput,
} from './contracts'
import { readAuthTabState, writeAuthTabState } from './tabState'

const logoutUnconfirmed: AuthProblem = {
  code: 'logout_unconfirmed',
  message: '服务端尚未确认退出。工作区已隐藏，请重新尝试退出。',
}

type AuthStatus = 'idle' | 'checking' | 'authenticated' | 'anonymous' | 'unavailable'
type AuthOperation = 'login' | 'register' | 'logout' | 'profile' | 'avatar'
type AuthSubmissionResult = { ok: true } | { ok: false; problem: AuthProblem | null }

export const useAuthStore = defineStore('auth', () => {
  const status = ref<AuthStatus>('idle')
  const user = ref<Account | null>(null)
  const session = ref<Session | null>(null)
  const problem = ref<AuthProblem | null>(null)
  const pending = ref<AuthOperation | null>(null)
  const workspaceVersion = ref(0)
  const sources = useSourcesStore()
  let checking: Promise<void> | null = null
  let generation = 0
  let observedRevision: string | null = null

  function clearWorkspace() {
    cancelWorkspaceRequests()
    setWorkspaceSessionRevision(null)
    sources.reset()
    setWorkspaceStorageOwner(null)
    workspaceVersion.value++
    user.value = null
    session.value = null
  }

  function accept(result: AuthenticatedAccount, revision: string) {
    if (user.value?.id !== result.user.id || user.value.workspace_id !== result.user.workspace_id) {
      clearWorkspace()
    }
    writeAuthTabState('signed-in')
    setWorkspaceStorageOwner(result.user.id)
    setWorkspaceSessionRevision(revision)
    observedRevision = revision
    user.value = result.user
    session.value = result.session
    problem.value = null
    status.value = 'authenticated'
  }

  function expireSession() {
    if (status.value !== 'authenticated' && status.value !== 'checking') return false
    generation++
    clearWorkspace()
    problem.value = { code: 'authentication_required', message: '登录已失效，请重新登录后继续。' }
    status.value = 'anonymous'
    return true
  }

  function restoreSession(): Promise<void> {
    if (checking) return checking
    if (pending.value || problem.value?.code === 'logout_unconfirmed') return Promise.resolve()
    const wasAuthenticated = status.value === 'authenticated'
    const ticket = ++generation
    clearWorkspace()
    status.value = 'checking'
    problem.value = null
    checking = Promise.resolve().then(async () => {
      let tabState: ReturnType<typeof readAuthTabState> = null
      try {
        if (ticket !== generation) return
        tabState = readAuthTabState()
        if (tabState === 'logout-pending') {
          problem.value = logoutUnconfirmed
          status.value = 'unavailable'
          return
        }
        // A session response describes the cookie only for the revision that was read.
        while (ticket === generation) {
          const revision = await waitForStableSession()
          if (ticket !== generation) return
          let result: AuthenticatedAccount
          try {
            result = await readAccount()
          } catch (cause) {
            if (ticket !== generation) return
            if (!isCurrentSessionRevision(revision, readSessionRevision())) continue
            observedRevision = revision
            throw cause
          }
          if (ticket !== generation) return
          if (!isCurrentSessionRevision(revision, readSessionRevision())) continue
          accept(result, revision)
          return
        }
      } catch (cause) {
        if (ticket !== generation) return
        const failure = authFailure(cause)
        if (failure.status === 401 && failure.code === 'authentication_required') {
          if (wasAuthenticated || tabState === 'signed-in') problem.value = failure
          status.value = 'anonymous'
        } else {
          problem.value = failure
          status.value = 'unavailable'
        }
      } finally {
        checking = null
      }
    })
    return checking
  }

  function ensureSession() {
    if (pending.value) return Promise.resolve()
    if (status.value === 'idle' || status.value === 'checking') return restoreSession()
    if (status.value === 'authenticated') {
      try {
        if (!isCurrentSessionRevision(observedRevision, readSessionRevision()))
          return restoreSession()
      } catch {
        return restoreSession()
      }
    }
    if (
      status.value === 'authenticated' &&
      session.value &&
      Date.parse(session.value.expires_at) <= Date.now()
    ) {
      return restoreSession()
    }
    return Promise.resolve()
  }

  function synchronizeSession() {
    if (pending.value || checking || problem.value?.code === 'logout_unconfirmed') return
    try {
      if (isCurrentSessionRevision(observedRevision, readSessionRevision())) return
    } catch {
      // Restore will surface the browser storage error without mounting private data.
    }
    void restoreSession()
  }

  function watchSessionChanges() {
    return onSessionRevisionChanged(synchronizeSession)
  }

  async function authenticate(
    operation: 'login' | 'register',
    request: () => Promise<AuthenticatedAccount>,
  ): Promise<AuthSubmissionResult> {
    if (pending.value || checking || problem.value?.code === 'logout_unconfirmed') {
      return { ok: false, problem: null }
    }
    pending.value = operation
    problem.value = null
    const ticket = ++generation
    const previousStatus = status.value
    clearWorkspace()
    let submissionProblem: AuthProblem | null = null
    try {
      const { result, revision } = await changeSession(request)
      if (ticket !== generation) return { ok: false, problem: null }
      if (isCurrentSessionRevision(revision, readSessionRevision())) {
        accept(result, revision)
        return { ok: true }
      }
    } catch (cause) {
      if (ticket === generation) {
        submissionProblem = authFailure(cause)
        status.value = previousStatus === 'unavailable' ? 'unavailable' : 'anonymous'
      }
    } finally {
      pending.value = null
    }
    await restoreSession()
    return status.value === 'authenticated'
      ? { ok: true }
      : { ok: false, problem: submissionProblem ?? problem.value }
  }

  function login(input: LoginInput) {
    return authenticate('login', () => loginAccount(input))
  }

  function register(input: RegisterInput) {
    return authenticate('register', () => registerAccount(input))
  }

  async function logout() {
    if (pending.value) return false
    pending.value = 'logout'
    generation++
    clearWorkspace()
    status.value = 'checking'
    problem.value = null
    let recheck = false
    let marked = false
    try {
      writeAuthTabState('logout-pending')
      marked = true
      const { revision } = await changeSession(logoutAccount)
      writeAuthTabState(null)
      if (isCurrentSessionRevision(revision, readSessionRevision())) {
        observedRevision = revision
        status.value = 'anonymous'
        return true
      }
      recheck = true
    } catch (cause) {
      problem.value = marked ? logoutUnconfirmed : authFailure(cause)
      status.value = 'unavailable'
      return false
    } finally {
      pending.value = null
    }
    if (recheck) await restoreSession()
    return (status.value as AuthStatus) === 'anonymous'
  }

  async function reconcileAccount(revision: string) {
    try {
      const result = await readAccount()
      if (isCurrentSessionRevision(revision, readSessionRevision())) {
        accept(result, revision)
      }
    } catch (cause) {
      if (!isCurrentSessionRevision(revision, readSessionRevision())) return
      const failure = authFailure(cause)
      if (failure.status === 401 && failure.code === 'authentication_required') {
        expireSession()
      }
    }
  }

  async function updateProfile(input: UpdateAccountInput): Promise<AuthSubmissionResult> {
    if (pending.value || checking || problem.value?.code === 'logout_unconfirmed') {
      return { ok: false, problem: null }
    }
    pending.value = 'profile'
    problem.value = null
    const ticket = ++generation
    let recheck = false
    let submissionProblem: AuthProblem | null = null
    try {
      const { result, revision } = await changeSession(() => updateAccount(input))
      if (ticket !== generation) return { ok: false, problem: null }
      if (!isCurrentSessionRevision(revision, readSessionRevision())) {
        recheck = true
      } else if (result.session_revoked) {
        clearWorkspace()
        problem.value = {
          code: 'session_revoked',
          message: '邮箱已修改，会话已失效，请用新邮箱重新登录。',
        }
        status.value = 'anonymous'
        return { ok: true }
      } else {
        user.value = result.user
        setWorkspaceSessionRevision(revision)
        observedRevision = revision
        return { ok: true }
      }
    } catch (cause) {
      if (ticket === generation) {
        submissionProblem = authFailure(cause)
        problem.value = submissionProblem
        if (
          submissionProblem.code === 'authentication_required' ||
          submissionProblem.code === 'service_unavailable' ||
          submissionProblem.code === 'unverified_response'
        ) {
          recheck = true
        } else {
          return { ok: false, problem: submissionProblem }
        }
      }
    } finally {
      pending.value = null
    }
    if (recheck) {
      await reconcileAccount(readSessionRevision().revision)
      return {
        ok: false,
        problem: submissionProblem ?? {
          code: 'unverified_response',
          message: '资料更新结果无法确认，请重新核对。',
        },
      }
    }
    return { ok: false, problem: submissionProblem ?? problem.value }
  }

  async function uploadAvatar(file: File): Promise<AuthSubmissionResult> {
    if (pending.value || checking || problem.value?.code === 'logout_unconfirmed') {
      return { ok: false, problem: null }
    }
    pending.value = 'avatar'
    try {
      const result = await submitAvatar(file)
      user.value = result.user
      return { ok: true }
    } catch (cause) {
      const failure = authFailure(cause)
      if (failure.code === 'authentication_required') expireSession()
      return { ok: false, problem: failure }
    } finally {
      pending.value = null
    }
  }

  async function removeAvatar(): Promise<AuthSubmissionResult> {
    if (pending.value || checking || problem.value?.code === 'logout_unconfirmed') {
      return { ok: false, problem: null }
    }
    pending.value = 'avatar'
    try {
      await deleteAccountAvatar()
      if (user.value) user.value = { ...user.value, avatar_version: null }
      return { ok: true }
    } catch (cause) {
      const failure = authFailure(cause)
      if (failure.code === 'authentication_required') expireSession()
      return { ok: false, problem: failure }
    } finally {
      pending.value = null
    }
  }

  return {
    status,
    user,
    session,
    problem,
    pending,
    workspaceVersion,
    ensureSession,
    restoreSession,
    login,
    register,
    logout,
    updateProfile,
    uploadAvatar,
    removeAvatar,
    expireSession,
    synchronizeSession,
    watchSessionChanges,
  }
})
