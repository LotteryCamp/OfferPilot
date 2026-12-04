import { expect, test } from '@playwright/test'

const oldUser = {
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
}

test('修改显示名提交失败后，保留旧资料并允许保留输入重试', async ({ page }, testInfo) => {
  await page.route('**/api/v1/auth/me', async (route) => {
    if (route.request().method() === 'PATCH') {
      await route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({ error: { code: 'internal_error', message: '账户服务暂时不可用' } }),
      })
      return
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        user: oldUser,
        session: { expires_at: '2099-12-31T23:59:59+00:00', remember: false },
      }),
    })
  })

  await page.route('**/api/v1/model-fact-access', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        enabled: false,
        disclosure: {
          provider: '示例模型服务商',
          model: null,
          purposes: ['requirement_extraction', 'candidate_planning', 'material_drafting'],
          fact_categories: ['basic', 'academic'],
          consent_scope: '授权归属当前用户并覆盖本人全部事项与全部模型处理用途。',
          data_handling: '请求经服务端出站网关发送，不包含账户凭据。',
          scope_version: 'fact-access-v1',
        },
        consent: null,
      }),
    })
  })

  await page.goto('/settings')
  await expect(page.locator('.account-name strong')).toHaveText('旧显示名')

  await page.getByRole('button', { name: '编辑', exact: true }).click()
  await page.locator('#edit-display-name').fill('新显示名')
  await page.getByRole('button', { name: '保存', exact: true }).click()

  // 保存失败：个人账户仍显示旧名称，编辑弹窗内显示无法确认的提示。
  await expect(page.getByTestId('account-feedback')).toContainText('无法确认')
  await expect(page.locator('.account-name strong')).toHaveText('旧显示名')
  // 保留输入，允许重试。
  await expect(page.locator('#edit-display-name')).toHaveValue('新显示名')

  await page.screenshot({
    path: testInfo.outputPath('profile-update-unverified.png'),
    fullPage: true,
  })
})
