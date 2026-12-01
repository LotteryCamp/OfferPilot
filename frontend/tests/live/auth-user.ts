import { randomUUID } from 'node:crypto'
import { expect, type APIRequestContext } from '@playwright/test'

export function createTestCredentials() {
  const unique = randomUUID()
  return {
    email: `qa-${unique}@example.com`,
    display_name: `联调用户 ${unique.slice(0, 8)}`,
    password: `test-${randomUUID()}`,
  }
}

export function postFromFrontend(
  request: APIRequestContext,
  baseURL: string | undefined,
  path: string,
  data?: object,
) {
  if (!baseURL) throw new Error('真实联调需要前端地址。')
  const frontend = new URL(baseURL)
  const url = new URL(path, frontend)
  if (url.origin !== frontend.origin) throw new Error('联调请求必须使用同源 API。')
  return request.post(url.href, { headers: { Origin: frontend.origin }, data })
}

export async function registerTestUser(
  request: APIRequestContext,
  baseURL: string | undefined,
  credentials = createTestCredentials(),
) {
  const response = await postFromFrontend(request, baseURL, '/api/v1/auth/register', credentials)
  expect(response.status()).toBe(201)
  const account = await response.json()
  expect(account.user).toMatchObject({ email: credentials.email, account_type: 'applicant' })
  expect(account.session.remember).toBe(false)
  return account
}
