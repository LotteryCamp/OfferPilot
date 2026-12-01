import { describe, expect, it } from 'vitest'
import {
  consentMatches,
  factAccessModeLabel,
  factAccessScopeLabel,
  factAccessState,
  sameDisclosure,
} from './factAccessContracts'

const disclosure = {
  provider: '测试服务商',
  model: null,
  purposes: ['requirement_extraction', 'candidate_planning', 'material_drafting'],
  fact_categories: [
    'basic',
    'academic',
    'language',
    'certificate',
    'competition',
    'experience',
    'other',
  ],
  consent_scope: '归属当前用户，覆盖全部事项与全部用途。',
  data_handling: '按用途发送事实键目录、事项相关事实值或所选事实值。',
  scope_version: 'fact-access-v1',
}
const consent = {
  consent_id: 'e0000000-0000-4000-8000-000000000001',
  fact_categories: [...disclosure.fact_categories],
  scope_version: disclosure.scope_version,
  status: 'active' as const,
  version_no: 1,
  created_at: '2026-11-20T00:00:00Z',
  revoked_at: null,
}

describe('用户级事实访问授权协议', () => {
  it('读取常驻授权状态与披露范围', () => {
    const state = factAccessState.parse({ enabled: true, disclosure, consent })
    expect(state.enabled).toBe(true)
    expect(state.disclosure.purposes).toContain('material_drafting')
    expect(consentMatches(consent, disclosure)).toBe(true)
  })
  it('开关关闭时授权记录为空', () => {
    expect(factAccessState.parse({ enabled: false, disclosure, consent: null }).enabled).toBe(false)
  })
  it('开关打开但缺少授权记录时拒绝读取', () => {
    expect(factAccessState.safeParse({ enabled: true, disclosure, consent: null }).success).toBe(
      false,
    )
  })
  it('拒绝与开关状态或披露范围不一致的授权记录', () => {
    expect(factAccessState.safeParse({ enabled: false, disclosure, consent }).success).toBe(false)
    for (const stale of [
      { ...consent, status: 'revoked' },
      { ...consent, scope_version: 'fact-access-v0' },
      { ...consent, fact_categories: ['basic'] },
    ]) {
      expect(factAccessState.safeParse({ enabled: true, disclosure, consent: stale }).success).toBe(
        false,
      )
    }
  })
  it('更换服务商或模型后现有常驻授权有效，新申请须核对当前披露', () => {
    const changed = { ...disclosure, provider: '其他服务商', model: '另一模型' }
    expect(factAccessState.parse({ enabled: true, disclosure: changed, consent }).enabled).toBe(
      true,
    )
    expect(sameDisclosure(disclosure, changed)).toBe(false)
  })
  it('撤回状态或撤回时间存在时不可继续使用', () => {
    expect(consentMatches({ ...consent, status: 'revoked' }, disclosure)).toBe(false)
    expect(consentMatches({ ...consent, revoked_at: '2026-11-20T01:00:00Z' }, disclosure)).toBe(
      false,
    )
  })
  it('披露版本或读取类别不一致时停止使用', () => {
    expect(consentMatches({ ...consent, scope_version: 'fact-access-v0' }, disclosure)).toBe(false)
    expect(
      consentMatches(
        {
          ...consent,
          fact_categories: consent.fact_categories.filter((value) => value !== 'other'),
        },
        disclosure,
      ),
    ).toBe(false)
  })
  it('类别顺序不影响校验，重复类别不能掩盖缺项', () => {
    expect(
      consentMatches(
        { ...consent, fact_categories: [...consent.fact_categories].reverse() },
        disclosure,
      ),
    ).toBe(true)
    expect(
      consentMatches(
        { ...consent, fact_categories: ['basic', 'academic', 'academic'] },
        disclosure,
      ),
    ).toBe(false)
  })
  it('披露版本、用途或说明变化后须重新确认', () => {
    expect(sameDisclosure(disclosure, { ...disclosure })).toBe(true)
    expect(sameDisclosure(disclosure, { ...disclosure, scope_version: 'fact-access-v2' })).toBe(
      false,
    )
    expect(sameDisclosure(disclosure, { ...disclosure, data_handling: '新说明' })).toBe(false)
    expect(
      sameDisclosure(disclosure, {
        ...disclosure,
        purposes: ['requirement_extraction', 'candidate_planning'],
      }),
    ).toBe(false)
  })
  it('未知类别保留原始说明', () => {
    expect(factAccessScopeLabel('future_category')).toBe('future_category')
    expect(factAccessScopeLabel('academic')).toContain('学业')
    expect(factAccessModeLabel('standing')).toContain('常驻')
    expect(factAccessModeLabel(undefined)).toContain('未读取')
  })
})
