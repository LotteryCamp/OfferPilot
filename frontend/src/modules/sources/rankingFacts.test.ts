import { describe, expect, it } from 'vitest'
import {
  assertSavedRanking,
  sameRankingVersion,
  rankingFact,
  rankingSaveInput,
  rankingSaveResponse,
} from './rankingFacts'

const saved = {
  fact_id: '90000000-0000-4000-8000-000000000001',
  version_id: '91000000-0000-4000-8000-000000000001',
  category: 'academic',
  fact_key: 'gpa.rank',
  title: null,
  value: { position: 18, cohort_size: 120, percentile: 15 },
  value_text: '18/120',
  scope: null,
  valid_from: null,
  trust_level: 'self',
  status: 'active',
  version_status: 'confirmed',
  version_no: 1,
  value_hash: 'a'.repeat(64),
  confirmed_at: '2026-11-20T00:00:00Z',
  superseded_at: null,
  revoked_at: null,
  created_at: '2026-11-20T00:00:00Z',
}

describe('个人成绩排名协议', () => {
  it('重读须匹配事实ID、版本和内容指纹', () => {
    const fact = rankingFact.parse(saved)
    expect(sameRankingVersion(fact, { ...fact })).toBe(true)
    expect(sameRankingVersion(fact, { ...fact, version_no: 2 })).toBe(false)
    expect(sameRankingVersion(fact, { ...fact, fact_id: crypto.randomUUID() })).toBe(false)
    expect(sameRankingVersion(fact, { ...fact, value_hash: 'b'.repeat(64) })).toBe(false)
    expect(sameRankingVersion(null, fact)).toBe(false)
    expect(sameRankingVersion(null, null)).toBe(true)
  })
  it('将前15%按百分数读取，不接受与名次不符的小数比例', () => {
    expect(rankingFact.parse(saved).value.percentile).toBe(15)
    expect(
      rankingFact.safeParse({ ...saved, value: { ...saved.value, percentile: 0.15 } }).success,
    ).toBe(false)
  })
  it('保留仅有百分位的记录，不反推出名次或人数', () => {
    const fact = rankingFact.parse({
      ...saved,
      value: { position: null, cohort_size: null, percentile: 15 },
    })
    expect(fact.value.position).toBeNull()
    expect(fact.value.cohort_size).toBeNull()
  })
  it('允许服务端四位小数舍入及极小比例舍入为零', () => {
    expect(
      rankingFact.safeParse({
        ...saved,
        value: { position: 1, cohort_size: 3, percentile: 33.3333 },
      }).success,
    ).toBe(true)
    expect(
      rankingFact.safeParse({
        ...saved,
        value: { position: 1, cohort_size: 10000000, percentile: 0 },
      }).success,
    ).toBe(true)
  })
  it('只接受当前有效的学业排名事实', () => {
    expect(rankingFact.safeParse({ ...saved, category: 'other' }).success).toBe(false)
    expect(rankingFact.safeParse({ ...saved, fact_key: 'gpa.score' }).success).toBe(false)
    expect(rankingFact.safeParse({ ...saved, status: 'revoked' }).success).toBe(false)
    expect(rankingFact.safeParse({ ...saved, version_status: 'superseded' }).success).toBe(false)
  })
  it('提交使用position/cohort_size，拒绝非法范围和旧字段', () => {
    const input = { value: { position: 18, cohort_size: 120 }, scope: null, valid_from: null }
    expect(rankingSaveInput.parse(input)).toEqual(input)
    expect(
      rankingSaveInput.safeParse({ ...input, value: { position: 121, cohort_size: 120 } }).success,
    ).toBe(false)
    expect(
      rankingSaveInput.safeParse({ ...input, value: { rank_position: 18, total_students: 120 } })
        .success,
    ).toBe(false)
  })
  it('保存响应须匹配提交内容并保留受影响候选', () => {
    const result = rankingSaveResponse.parse({
      fact: saved,
      created: false,
      affected_plans: [
        {
          plan_id: 'e0000000-0000-4000-8000-000000000001',
          matter_id: 'a0000000-0000-4000-8000-000000000001',
          matter_goal: '推免申请',
          version_no: 1,
          changed_fact_keys: ['gpa.rank'],
        },
      ],
      affected_matters: [
        {
          matter_id: 'a0000000-0000-4000-8000-000000000001',
          goal: '推免申请',
          plan_count: 1,
        },
      ],
    })
    expect(result.affected_plans).toHaveLength(1)
    expect(result.affected_plans[0]?.changed_fact_keys).toEqual(['gpa.rank'])
    expect(result.affected_matters).toHaveLength(1)
    const input = { value: { position: 18, cohort_size: 120 }, scope: null, valid_from: null }
    expect(() => assertSavedRanking(result.fact, input)).not.toThrow()
    expect(() => assertSavedRanking(result.fact, { ...input, scope: '不同统计范围' })).toThrow()
    expect(() =>
      assertSavedRanking(result.fact, { ...input, value: { position: 19, cohort_size: 120 } }),
    ).toThrow()
  })
})
