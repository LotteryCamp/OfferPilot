import { createServer, type Server } from 'node:http'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { http, setWorkspaceSessionRevision } from '../../src/shared/http'

const revisionKey = 'offerpilot:session-revision'
const changeKey = 'offerpilot:session-change:test'

const storage: Storage = {
  getItem(key: string) {
    return Object.prototype.hasOwnProperty.call(storage, key)
      ? String((storage as unknown as Record<string, unknown>)[key])
      : null
  },
  setItem(key: string, value: string) {
    ;(storage as unknown as Record<string, unknown>)[key] = String(value)
  },
  removeItem(key: string) {
    delete (storage as unknown as Record<string, unknown>)[key]
  },
  clear() {
    for (const key of Object.keys(storage)) {
      delete (storage as unknown as Record<string, unknown>)[key]
    }
  },
  key(index: number) {
    return Object.keys(storage)[index] ?? null
  },
} as Storage

let server: Server

beforeAll(async () => {
  Object.defineProperty(globalThis, 'window', {
    value: { localStorage: storage, addEventListener() {}, removeEventListener() {} },
    configurable: true,
  })
  server = createServer((request, response) => {
    response.writeHead(200, { 'Content-Type': 'application/json' })
    response.end(JSON.stringify({ path: request.url }))
  })
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
  const address = server.address()
  if (address === null || typeof address === 'string') throw new Error('测试服务器未启动')
  http.defaults.baseURL = `http://127.0.0.1:${address.port}/api/v1`
})

afterEach(() => {
  storage.removeItem(revisionKey)
  storage.removeItem(changeKey)
  setWorkspaceSessionRevision(null)
})

afterAll(() => new Promise<void>((resolve) => server.close(() => resolve())))

function markSessionChange() {
  storage.setItem(revisionKey, 'revision-1')
  setWorkspaceSessionRevision('revision-1')
  storage.setItem(changeKey, String(Date.now()))
}

describe('会话变更期间的请求边界', () => {
  it('资料更新请求照常发送', async () => {
    markSessionChange()
    const response = await http.patch('/auth/me', { display_name: '测试用户' })
    expect(response.status).toBe(200)
    expect(response.data).toMatchObject({ path: '/api/v1/auth/me' })
  })

  it('业务请求在确认会话前取消', async () => {
    markSessionChange()
    await expect(http.get('/matters')).rejects.toThrow('账户会话已变化')
  })
})
