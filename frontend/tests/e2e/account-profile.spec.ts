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

  await page.goto('/account')
  await expect(page.locator('.account-name strong')).toHaveText('旧显示名')

  await page.locator('#edit-display-name').fill('新显示名')
  await page.getByRole('button', { name: '保存显示名称' }).click()

  // 保存失败：个人账户仍显示旧名称，编辑资料显示无法确认的提示。
  await expect(page.getByTestId('account-feedback')).toContainText('无法确认')
  await expect(page.locator('.account-name strong')).toHaveText('旧显示名')
  // 保留输入，允许重试。
  await expect(page.locator('#edit-display-name')).toHaveValue('新显示名')

  await page.screenshot({
    path: testInfo.outputPath('profile-update-unverified.png'),
    fullPage: true,
  })
})
