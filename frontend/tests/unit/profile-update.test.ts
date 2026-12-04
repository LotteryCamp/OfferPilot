import { AxiosError, AxiosHeaders } from 'axios'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AuthenticatedAccount } from '../../src/modules/auth/contracts'
import { useAuthStore } from '../../src/modules/auth/store'

const mocks = vi.hoisted(() => ({
  updateAccount: vi.fn(),
  readAccount: vi.fn(),
}))

vi.mock('../../src/modules/auth/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../src/modules/auth/api')>()
  return { ...actual, updateAccount: mocks.updateAccount, readAccount: mocks.readAccount }
})

function memoryStorage(): Storage {
  const store = new Map<string, string>()
  return {
    get length() {
      return store.size
    },
    clear() {
      store.clear()
    },
    getItem(key: string) {
      return store.has(key) ? store.get(key)! : null
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null
    },
    removeItem(key: string) {
      store.delete(key)
    },
    setItem(key: string, value: string) {
      store.set(key, String(value))
    },
  } as Storage
}

const localStorage = memoryStorage()
const sessionStorage = memoryStorage()
const revisionKey = 'offerpilot:session-revision'

const oldAccount: AuthenticatedAccount = {
  user: {
    id: 'a0000000-0000-4000-8000-000000000001',
    email: 'old@example.com',
    display_name: '旧显示名',
    account_type: 'applicant',
    status: 'active',
    workspace_id: 'b0000000-0000-4000-8000-000000000001',
    created_at: '2026-01-01T00:00:00+00:00',
    updated_at: '2026-01-01T00:00:00+00:00',
    deleted_at: null,
    avatar_version: null,
  },
  session: {
    expires_at: '2026-12-31T23:59:59+00:00',
    remember: false,
  },
}

function serverError(status: number) {
  return new AxiosError('HTTP error', AxiosError.ERR_BAD_RESPONSE, undefined, undefined, {
    status,
    statusText: '',
    data: { error: { code: 'internal_error', message: '账户服务暂时不可用' } },
    headers: new AxiosHeaders(),
    config: { headers: new AxiosHeaders() },
  })
}

function timeoutError() {
  return new AxiosError('timeout of 15000ms exceeded', AxiosError.ECONNABORTED)
}

function unauthorizedError() {
  return new AxiosError('HTTP error', AxiosError.ERR_BAD_REQUEST, undefined, undefined, {
    status: 401,
    statusText: '',
    data: { error: { code: 'authentication_required', message: '登录已失效，请重新登录后继续。' } },
    headers: new AxiosHeaders(),
    config: { headers: new AxiosHeaders() },
  })
}

beforeEach(() => {
  Object.defineProperty(globalThis, 'window', {
    value: { localStorage, addEventListener() {}, removeEventListener() {} },
    configurable: true,
  })
  Object.defineProperty(globalThis, 'sessionStorage', {
    value: sessionStorage,
    configurable: true,
  })
  localStorage.clear()
  sessionStorage.clear()
  setActivePinia(createPinia())
})

afterEach(() => {
  mocks.updateAccount.mockReset()
  mocks.readAccount.mockReset()
})

describe('资料更新结果无法确认时', () => {
  it('PATCH 返回 5xx，会话恢复后仍读到旧资料时，报告未确认并保留旧值', async () => {
    mocks.updateAccount.mockRejectedValue(serverError(500))
    mocks.readAccount.mockResolvedValue(oldAccount)
    const store = useAuthStore()

    const result = await store.updateProfile({ display_name: '新显示名' })

    expect(result.ok).toBe(false)
    if (result.ok) throw new Error('未预期地报告了成功')
    expect(result.problem?.code).toBe('service_unavailable')
    expect(store.user).toEqual(oldAccount.user)
    expect(store.status).toBe('authenticated')
  })

  it('PATCH 超时，会话恢复后仍读到旧资料时，报告未确认并保留旧值', async () => {
    mocks.updateAccount.mockRejectedValue(timeoutError())
    mocks.readAccount.mockResolvedValue(oldAccount)
    const store = useAuthStore()

    const result = await store.updateProfile({ display_name: '新显示名' })

    expect(result.ok).toBe(false)
    if (result.ok) throw new Error('未预期地报告了成功')
    expect(result.problem?.code).toBe('service_unavailable')
    expect(store.user).toEqual(oldAccount.user)
    expect(store.status).toBe('authenticated')
  })

  it('重读账户返回过期 401 且会话版本已变化时，不使已恢复的会话失效', async () => {
    mocks.readAccount.mockResolvedValue(oldAccount)
    const store = useAuthStore()
    await store.restoreSession()
    expect(store.status).toBe('authenticated')

    mocks.updateAccount.mockRejectedValue(serverError(500))
    mocks.readAccount.mockImplementation(async () => {
      localStorage.setItem(revisionKey, 'another-tab-revision')
      throw unauthorizedError()
    })

    const result = await store.updateProfile({ display_name: '新显示名' })

    expect(result.ok).toBe(false)
    if (result.ok) throw new Error('未预期地报告了成功')
    expect(result.problem?.code).toBe('service_unavailable')
    expect(store.status).toBe('authenticated')
    expect(store.user).toEqual(oldAccount.user)
  })
})
