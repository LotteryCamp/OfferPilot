import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { postFromFrontend, registerTestUser } from './auth-user'

const matters = '/api/v1/matters'
const factAccessPath = '/api/v1/model-fact-access'
const notice = 'https://math.fzu.edu.cn/info/1171/10393.htm'

test.skip(
  process.env.OFFERPILOT_RANKING_RECHECK_TEST !== '1',
  '需要独立可写数据库、真实公开来源及未配置外部模型密钥的测试后端。',
)

for (const pageKind of ['workspace', 'stale-save-prop'] as const) {
  test(`保存并重新自查提交真实 Agent 请求（${pageKind}）`, async ({ page, baseURL }) => {
    const request = page.request
    const account = await registerTestUser(request, baseURL)
    const created = await postFromFrontend(request, baseURL, matters, {
      goal: `QA 福州大学 2027 届公开推免通知 ${randomUUID()}`,
      type_code: 'pre_recommend',
      scope_year: 2027,
      scope_attrs: { school: '福州大学' },
    })
    expect(created.status()).toBe(201)
    const { matter } = await created.json()
    const context = `${matters}/${matter.id}`
    const imported = await postFromFrontend(request, baseURL, `${context}/sources/read`, {
      url: notice,
      publisher: '福州大学数学与统计学院',
      scope: '2027 届、本院、校内推免推荐',
      scope_year: 2027,
    })
    expect(imported.status()).toBe(201)
    const factAccessUrl = new URL(factAccessPath, imported.url())
    const factAccess = await request.put(factAccessUrl.href, {
      headers: { Origin: factAccessUrl.origin },
      data: { enabled: true },
    })
    expect(factAccess.status()).toBe(200)

    await page.goto(
      pageKind === 'workspace'
        ? `/matters/${matter.id}/sources`
        : `/tests/live/fixtures/ranking-recheck.html?matter=${encodeURIComponent(matter.id)}`,
    )
    await expect(page.getByTestId('fact-access-active')).toBeVisible()
    const manual = page.getByTestId('analysis-start')
    if (pageKind === 'stale-save-prop') await expect(manual).toBeDisabled()
    else {
      await expect(manual).toBeEnabled()
      await page.getByTestId('ranking-open').click()
    }
    await page.locator('#ranking-rankPosition').fill('18')
    await page.locator('#ranking-totalStudents').fill('120')
    await page.getByText('我已核对这两项信息采用同一统计范围，并确认填写内容真实。').click()

    const factPath = '/api/v1/facts'
    const runPath = `${context}/agent-runs`
    const factSaved = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' && new URL(response.url()).pathname === factPath,
    )
    const run = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' && new URL(response.url()).pathname === runPath,
    )
    const [saved, analysed] = await Promise.all([
      factSaved,
      run,
      page.getByTestId('ranking-save').click(),
    ])
    expect(saved.status()).toBe(201)
    const { fact } = await saved.json()
    expect(fact).toMatchObject({
      category: 'academic',
      fact_key: 'gpa.rank',
      value: { position: 18, cohort_size: 120, percentile: 15 },
      version_no: 1,
    })
    await expect(page.getByTestId('ranking-saved')).toHaveAttribute('data-fact-id', fact.fact_id)
    expect(analysed.status()).toBe(200)
    const requestBody = analysed.request().postDataJSON()
    expect(requestBody.source_urls).toEqual([notice])
    expect(requestBody).not.toHaveProperty('confirmed_facts')
    expect(requestBody).not.toHaveProperty('fact_access_grant_id')
    const result = (await analysed.json()).run
    expect(result).toMatchObject({
      status: '失败',
      persisted_plan_id: null,
      written_tasks: [],
      error: { code: 'MODEL_ERROR' },
    })
    await expect(page.getByTestId('analysis-result')).toHaveAttribute('data-run-id', result.run_id)
    if (pageKind === 'stale-save-prop') await expect(manual).toBeDisabled()
    else {
      const scopedKey = `offerpilot:account:${account.user.id}:analysis:${matter.id}`
      const legacyKey = `offerpilot:analysis:${matter.id}`
      const saved = await page.evaluate(
        ([scoped, legacy]) => {
          const value = sessionStorage.getItem(scoped)
          if (value === null) throw new Error('缺少已保存的分析标识')
          sessionStorage.setItem(legacy, value)
          sessionStorage.removeItem(scoped)
          return JSON.parse(value)
        },
        [scopedKey, legacyKey] as const,
      )
      expect(saved.operationId).toBe(requestBody.operation_id)
      await page.reload()
      await expect(page.getByTestId('analysis-result')).toHaveAttribute(
        'data-run-id',
        result.run_id,
      )
      expect(await page.evaluate((key) => sessionStorage.getItem(key), legacyKey)).toBeNull()
      expect(
        await page.evaluate((key) => JSON.parse(sessionStorage.getItem(key) ?? 'null'), scopedKey),
      ).toEqual(saved)
    }
    await page.getByTestId('analysis-panel').getByRole('link', { name: '查看候选计划 →' }).click()
    await expect(page).toHaveURL(new RegExp(`/matters/${matter.id}/plan$`))
    await expect(page.getByTestId('plan-page')).toBeVisible()
    await expect(page.getByText('当前事项暂无候选计划', { exact: true })).toBeVisible()
  })
}
