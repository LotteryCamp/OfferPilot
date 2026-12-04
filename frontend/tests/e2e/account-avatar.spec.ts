import { expect, test } from '@playwright/test'

const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
  'base64',
)

const user = {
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

test('个人资料页可以更换与移除头像', async ({ page }, testInfo) => {
  let putCount = 0

  await page.route('**/api/v1/auth/me', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        user,
        session: { expires_at: '2099-12-31T23:59:59+00:00', remember: false },
      }),
    })
  })

  await page.route('**/api/v1/auth/avatar*', async (route) => {
    const method = route.request().method()
    if (method === 'PUT') {
      putCount += 1
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ user: { ...user, avatar_version: 'v2' } }),
      })
      return
    }
    if (method === 'DELETE') {
      await route.fulfill({ status: 204 })
      return
    }
    await route.fulfill({ status: 200, contentType: 'image/png', body: PNG })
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
  await expect(page.locator('.account-avatar')).toHaveText('旧')

  await page.getByRole('button', { name: '编辑', exact: true }).click()
  const fileInput = page.locator('input[type="file"]')
  await fileInput.setInputFiles({
    name: 'too-large.png',
    mimeType: 'image/png',
    buffer: Buffer.alloc(2 * 1024 * 1024 + 1),
  })
  await expect(page.getByTestId('avatar-feedback')).toContainText('不能超过 2 MB')
  expect(putCount).toBe(0)

  await fileInput.setInputFiles({ name: 'avatar.png', mimeType: 'image/png', buffer: PNG })
  await expect(page.locator('.edit-avatar img')).toBeVisible()
  expect(putCount).toBe(0)

  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByTestId('avatar-feedback')).toContainText('头像已更新')
  await expect(page.locator('.edit-avatar img')).toBeVisible()
  expect(putCount).toBe(1)

  await page.screenshot({
    path: testInfo.outputPath('account-avatar-dialog.png'),
    fullPage: true,
  })

  await page.keyboard.press('Escape')
  await expect(page.locator('.account-avatar img')).toBeVisible()
  await expect(page.locator('.settings-avatar img')).toBeVisible()

  await page.screenshot({
    path: testInfo.outputPath('account-avatar-uploaded.png'),
    fullPage: true,
  })

  await page.getByRole('button', { name: '编辑', exact: true }).click()
  await fileInput.setInputFiles({ name: 'discarded.png', mimeType: 'image/png', buffer: PNG })
  await expect(page.locator('.edit-avatar img')).toBeVisible()
  await page.getByRole('button', { name: '取消', exact: true }).click()
  await expect(page.getByRole('dialog')).toBeHidden()
  expect(putCount).toBe(1)

  await page.getByRole('button', { name: '编辑', exact: true }).click()
  await expect(page.locator('.edit-avatar img')).toBeVisible()
  await page.getByRole('button', { name: '移除头像' }).click()
  await expect(page.locator('.edit-avatar')).toHaveText('旧')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByTestId('avatar-feedback')).toContainText('头像已移除')

  await page.keyboard.press('Escape')
  await expect(page.locator('.account-avatar')).toHaveText('旧')
  await expect(page.locator('.settings-avatar')).toHaveText('旧')

  await page.screenshot({
    path: testInfo.outputPath('account-avatar.png'),
    fullPage: true,
  })
})
