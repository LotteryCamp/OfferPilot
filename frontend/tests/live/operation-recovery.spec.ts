import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { postFromFrontend, registerTestUser } from './auth-user'

test('旧版候选决定在刷新后沿用原操作标识完成重试', async ({ page, context, baseURL }) => {
  const account = await registerTestUser(page.request, baseURL)
  const created = await postFromFrontend(page.request, baseURL, '/api/v1/matters', {
    goal: `候选决定联调 ${randomUUID()}`,
    type_code: 'pre_recommend',
    scope_year: 2027,
    scope_attrs: {},
  })
  expect(created.status()).toBe(201)
  const { matter } = await created.json()
  const candidate = await postFromFrontend(
    page.request,
    baseURL,
    `/api/v1/matters/${matter.id}/candidate-plans`,
    { items: [{ client_item_id: 'review', title: '核对申请材料' }] },
  )
  expect(candidate.status()).toBe(201)
  const { plan } = await candidate.json()
  const scopedKey = `offerpilot:account:${account.user.id}:plan-decision:${matter.id}:${plan.id}`
  const legacyKey = `offerpilot.plan-decision.${matter.id}.${plan.id}`
  const decision = page.getByTestId('plan-decision')
  const reviewed = page.getByText('我已核对计划条目、官方截止与来源依据', { exact: true })
  const reject = page.getByTestId('plan-reject')

  await page.goto(`/matters/${matter.id}/plan?plan=${plan.id}`)
  await expect(decision).toHaveAttribute('data-plan-status', 'pending')
  await reviewed.click()
  await context.setOffline(true)
  try {
    await reject.click()
    await expect(reject).toHaveText('重试拒绝')
    await expect(reject).toBeEnabled()
  } finally {
    await context.setOffline(false)
  }

  // 以旧版格式保留浏览器实际产生的待重试标识。
  const original = await page.evaluate(
    ([scoped, legacy]) => {
      const saved = sessionStorage.getItem(scoped)
      if (saved === null) throw new Error('缺少待重试操作标识')
      sessionStorage.setItem(legacy, saved)
      sessionStorage.removeItem(scoped)
      return JSON.parse(saved)
    },
    [scopedKey, legacyKey] as const,
  )
  await page.reload()
  await expect(reject).toHaveText('重试拒绝')
  await expect(page.getByTestId('plan-confirm')).toBeDisabled()
  expect(await page.evaluate((key) => sessionStorage.getItem(key), legacyKey)).toBeNull()
  expect(
    await page.evaluate((key) => JSON.parse(sessionStorage.getItem(key) ?? 'null'), scopedKey),
  ).toEqual(original)

  await reviewed.click()
  const [rejected] = await Promise.all([
    page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === `/api/v1/candidate-plans/${plan.id}/reject` &&
        response.request().method() === 'POST',
    ),
    reject.click(),
  ])
  expect(rejected.status()).toBe(200)
  expect(await rejected.request().headerValue('Idempotency-Key')).toBe(original.key)
  await expect(decision).toHaveAttribute('data-plan-status', 'rejected')
})
