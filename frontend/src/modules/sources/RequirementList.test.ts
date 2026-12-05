import { createSSRApp } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { renderToString } from 'vue/server-renderer'
import { describe, expect, it } from 'vitest'
import RequirementList from './RequirementList.vue'
import type { Snapshot } from './contracts'

const sourceId = 'b0000000-0000-4000-8000-000000000001'
const snapshotId = 'b0000000-0000-4000-8000-000000000002'
const snapshotKey = `${sourceId}/${snapshotId}`
type Requirement = Snapshot['requirements'][number]

function requirement(overrides: Partial<Requirement> = {}): Requirement {
  return {
    id: 'b0000000-0000-4000-8000-000000000003',
    matter_id: 'a0000000-0000-4000-8000-000000000001',
    snapshot_id: snapshotId,
    field_key: 'gpa.rank',
    label: '成绩排名',
    obligation_nature: 'required',
    extract_status: 'checked',
    scope: '2027 届本科生',
    value_text: '成绩排名前 20%',
    value_type: 'text',
    confidence: null,
    checked_at: null,
    evidence: [],
    self_check: null,
    ...overrides,
  }
}

async function render(
  requirements: Requirement[],
  availableSnapshots = new Set<string>(),
  ranking: { rankingConfirmedAt?: string; rankingVersion?: number } = {},
) {
  const snapshot: Snapshot = {
    id: snapshotId,
    source_id: sourceId,
    version_no: 1,
    content_hash: 'a'.repeat(64),
    title: '推免申请通知',
    published_date: null,
    text: null,
    fragments: [],
    fetched_at: null,
    is_current: true,
    requirements,
  }
  const router = createRouter({
    history: createMemoryHistory('/preview/'),
    routes: [{ path: '/facts', name: 'facts', component: () => import('../facts/FactsPage.vue') }],
  })
  await router.push('/facts')
  return renderToString(
    createSSRApp(RequirementList, { snapshot, availableSnapshots, ...ranking }).use(router),
  )
}

describe('条件列表的自查展示', () => {
  it('同一快照默认展示最近保存的整批要求，历史结论保留在切换入口', async () => {
    const html = await render([
      requirement({ created_at: '2026-11-30T01:00:00Z', label: '旧排名条件' }),
      requirement({
        id: 'b0000000-0000-4000-8000-000000000005',
        created_at: '2026-11-30T02:00:00Z',
        label: '本次排名条件',
      }),
      requirement({
        id: 'b0000000-0000-4000-8000-000000000006',
        created_at: '2026-11-30T02:00:00Z',
        label: '本次学分条件',
      }),
    ])
    expect(html).toContain('本次排名条件')
    expect(html).toContain('第 1 / 2 条')
    expect(html).not.toContain('旧排名条件')
    expect(html).toContain('历史记录')
    expect(html).toContain('本快照累计 3 条记录')
    expect(html.match(/data-testid="requirement-card"/g)).toHaveLength(1)
  })

  it('旧接口记录缺少保存时间时保留展示和核对提示', async () => {
    const html = await render([requirement({ label: '未提供保存时间的条件' })])
    expect(html).toContain('未提供保存时间的条件')
    expect(html).toContain('当前记录未提供保存时间')
  })

  it('排名确认晚于结果保存时提示重新自查', async () => {
    const html = await render([requirement({ created_at: '2026-11-30T01:00:00Z' })], new Set(), {
      rankingConfirmedAt: '2026-11-30T02:00:00Z',
      rankingVersion: 2,
    })
    expect(html).toContain('data-testid="requirement-ranking-changed"')
    expect(html).toContain('本人排名 v2的确认时间晚于所选结果的保存时间')
  })

  it('结果保存晚于排名确认时保留接口结论', async () => {
    const html = await render(
      [
        requirement({
          created_at: '2026-11-30T03:00:00Z',
          self_check: {
            conclusion: 'needs_user_review',
            reason: '原文依据待核对',
            missing_fields: [],
            computed_deadline_at: null,
            gaps: [],
          },
        }),
      ],
      new Set(),
      { rankingConfirmedAt: '2026-11-30T02:00:00Z', rankingVersion: 2 },
    )
    expect(html).not.toContain('data-testid="requirement-ranking-changed"')
    expect(html).toContain('原文依据待核对')
    expect(html).toContain('data-conclusion="needs_user_review"')
  })

  it('空快照提示等待分析，保留当前快照标识', async () => {
    const html = await render([])
    expect(html).toContain(`data-snapshot-id="${snapshotId}"`)
    expect(html).toContain('已读取，待分析')
    expect(html).toContain('此快照尚无关联要求，可先查看原文。')
    expect(html).not.toContain('data-testid="requirement-card"')
  })

  it.each([
    ['matched', '按现有信息符合'],
    ['not_matched', '按现有信息不符合'],
    ['missing_info', '待补充信息'],
    ['needs_user_review', '待用户核对'],
  ])('显示 %s 的结论、原因及要求性质', async (conclusion, label) => {
    const html = await render([
      requirement({
        self_check: {
          conclusion,
          reason: '按本人当前事项的排名信息核对',
          missing_fields: [],
          computed_deadline_at: null,
          gaps: [],
        },
      }),
    ])
    expect(html).toContain(`data-conclusion="${conclusion}"`)
    expect(html).toContain(label)
    expect(html).toContain('按本人当前事项的排名信息核对')
    expect(html).toContain('必需')
    expect(html).toContain('已执行检查')
    expect(html).not.toContain('待补充信息项：')
    expect(html).not.toContain('按规则计算的截止时间：')
  })

  it.each([null, undefined])('没有自查结果时展示待核对说明', async (self_check) => {
    const html = await render([requirement({ self_check, extract_status: 'to_review' })])
    expect(html).toContain('待核对')
    expect(html).toContain('尚无可读取的个人自查结果，请先核对下方来源依据。')
    expect(html).not.toContain('data-testid="self-check"')
    expect(html).not.toContain('按现有信息符合')
  })

  it('显示缺项、缺口定位及北京时间，并提供已返回快照的入口', async () => {
    const html = await render(
      [
        requirement({
          self_check: {
            conclusion: 'missing_info',
            reason: '缺少本人排名信息',
            missing_fields: ['gpa.rank'],
            missing_names: { 'gpa.rank': '本人排名和参与排名的总人数' },
            computed_deadline_at: '2026-09-10T07:00:00Z',
            gaps: [
              {
                gap_type: 'missing_personal_fact',
                description: '请补充本人排名和参与排名总人数',
                locator: '申请条件第2项',
                source_id: sourceId,
                snapshot_id: snapshotId,
              },
            ],
          },
        }),
      ],
      new Set([snapshotKey]),
    )
    expect(html).toContain('待补充：本人排名和参与排名的总人数')
    expect(html).toContain('请补充本人排名和参与排名总人数')
    expect(html).toContain('原文位置：申请条件第2项')
    expect(html).toContain('15:00（北京时间）')
    expect(html).toContain('查看缺口对应快照')
  })

  it('未注册的缺失键提供补充事实入口', async () => {
    const html = await render([
      requirement({
        label: '应修学分与排名要求',
        self_check: {
          conclusion: 'missing_info',
          reason: '缺少应修学分与排名信息',
          missing_fields: ['all_required_credits', 'gpa.rank', '合规推荐信还缺2份'],
          missing_names: { all_required_credits: '是否修完规定学分', 'gpa.rank': '成绩排名' },
          computed_deadline_at: null,
          gaps: [],
        },
      }),
    ])
    expect(html).toContain('补充「是否修完规定学分」')
    expect(html).toContain('href="/preview/facts?category=other')
    expect(html).toContain('fact_key=all_required_credits')
    expect(html).not.toContain('补充「gpa.rank」')
    expect(html).not.toContain('补充「合规推荐信还缺2份」')
  })

  it('未返回缺口对应快照时保留缺口说明', async () => {
    const html = await render([
      requirement({
        self_check: {
          conclusion: 'needs_user_review',
          reason: '请核对适用范围',
          missing_fields: [],
          computed_deadline_at: null,
          gaps: [
            {
              gap_type: 'scope_uncertain',
              description: '请核对本人是否属于通知适用范围',
              locator: null,
              source_id: sourceId,
              snapshot_id: snapshotId,
            },
          ],
        },
      }),
    ])
    expect(html).toContain('请核对本人是否属于通知适用范围')
    expect(html).not.toContain('查看缺口对应快照')
    expect(html).not.toContain('原文位置：')
  })

  it.each([true, false])('根据出处快照是否可用显示入口或核对提示：%s', async (available) => {
    const html = await render(
      [
        requirement({
          checked_at: '2026-09-10T07:00:00Z',
          evidence: [
            {
              id: 'b0000000-0000-4000-8000-000000000004',
              source_id: sourceId,
              snapshot_id: snapshotId,
              locator_kind: 'section',
              locator: '申请条件第2项',
              quote: '成绩排名位于前 20%',
              quote_hash: null,
              fetched_at: null,
            },
          ],
        }),
      ],
      available ? new Set([snapshotKey]) : new Set(),
    )
    expect(html).toContain('原文位置 · 申请条件第2项')
    expect(html).toContain('成绩排名位于前 20%')
    expect(html).toContain('适用范围：2027 届本科生')
    expect(html).toContain('检查时间：')
    expect(html).not.toContain(`来源 ${sourceId} / 快照 ${snapshotId}`)
    expect(html.includes('查看该出处快照')).toBe(available)
    expect(html.includes('本列表未返回该出处快照，请按标识核对。')).toBe(!available)
  })

  it('缺少适用范围或出处时提示核对', async () => {
    const html = await render([requirement({ value_text: null, scope: null })])
    expect(html).toContain('未提供，需核对')
    expect(html).toContain('尚未提供出处定位，需补充后核对。')
  })

  it('原文中的 HTML 作为文字显示', async () => {
    const html = await render([
      requirement({
        label: '<img src=x>',
        evidence: [
          {
            id: 'b0000000-0000-4000-8000-000000000004',
            source_id: sourceId,
            snapshot_id: snapshotId,
            locator_kind: 'section',
            locator: '正文',
            quote: '<script>alert(1)</script>',
            quote_hash: null,
            fetched_at: null,
          },
        ],
      }),
    ])
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;')
    expect(html).toContain('&lt;img src=x&gt;')
    expect(html).not.toContain('<script>')
    expect(html).not.toContain('<img src=x>')
  })
})
