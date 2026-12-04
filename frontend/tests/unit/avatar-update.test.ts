import { AxiosError, AxiosHeaders } from 'axios'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AuthenticatedAccount } from '../../src/modules/auth/contracts'
import { useAuthStore } from '../../src/modules/auth/store'

const mocks = vi.hoisted(() => ({
  uploadAvatar: vi.fn(),
  removeAvatar: vi.fn(),
  readAccount: vi.fn(),
}))

vi.mock('../../src/modules/auth/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../src/modules/auth/api')>()
  return {
    ...actual,
    uploadAvatar: mocks.uploadAvatar,
    removeAvatar: mocks.removeAvatar,
    readAccount: mocks.readAccount,
  }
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

const account: AuthenticatedAccount = {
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

function avatarFile() {
  return new File([new Uint8Array([137, 80, 78, 71])], 'avatar.png', { type: 'image/png' })
}

function errorResponse(status: number, code: string, message: string) {
  return new AxiosError('HTTP error', AxiosError.ERR_BAD_RESPONSE, undefined, undefined, {
    status,
    statusText: '',
    data: { error: { code, message } },
    headers: new AxiosHeaders(),
    config: { headers: new AxiosHeaders() },
  })
}

async function authenticatedStore() {
  mocks.readAccount.mockResolvedValue(account)
  const store = useAuthStore()
  await store.restoreSession()
  expect(store.status).toBe('authenticated')
  return store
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
  mocks.uploadAvatar.mockReset()
  mocks.removeAvatar.mockReset()
  mocks.readAccount.mockReset()
})

describe('头像更新', () => {
  it('上传成功后更新账户头像版本', async () => {
    const store = await authenticatedStore()
    mocks.uploadAvatar.mockResolvedValue({
      user: { ...account.user, avatar_version: 'v2' },
    })

    const result = await store.uploadAvatar(avatarFile())

    expect(result.ok).toBe(true)
    expect(store.user?.avatar_version).toBe('v2')
    expect(store.pending).toBeNull()
  })

  it('移除成功后清空头像版本', async () => {
    const store = await authenticatedStore()
    store.user = { ...account.user, avatar_version: 'v2' }
    mocks.removeAvatar.mockResolvedValue(undefined)

    const result = await store.removeAvatar()

    expect(result.ok).toBe(true)
    expect(store.user?.avatar_version).toBeNull()
    expect(store.pending).toBeNull()
  })

  it('上传失败时保留原头像并返回错误', async () => {
    const store = await authenticatedStore()
    store.user = { ...account.user, avatar_version: 'v1' }
    mocks.uploadAvatar.mockRejectedValue(
      errorResponse(413, 'avatar_too_large', '头像图片不能超过 2 MB'),
    )

    const result = await store.uploadAvatar(avatarFile())

    expect(result.ok).toBe(false)
    if (result.ok) throw new Error('未预期地报告了成功')
    expect(result.problem?.code).toBe('avatar_too_large')
    expect(store.user?.avatar_version).toBe('v1')
    expect(store.status).toBe('authenticated')
  })

  it('上传遇到会话失效时结束当前会话', async () => {
    const store = await authenticatedStore()
    mocks.uploadAvatar.mockRejectedValue(
      errorResponse(401, 'authentication_required', '需要登录后访问'),
    )

    const result = await store.uploadAvatar(avatarFile())

    expect(result.ok).toBe(false)
    expect(store.status).toBe('anonymous')
    expect(store.user).toBeNull()
  })
})
