import { z } from 'zod'
import { factRecord, factWriteResult } from '../facts/contracts'

const positiveInteger = z.number().int().positive().max(Number.MAX_SAFE_INTEGER)
const rankValue = z
  .object({
    position: positiveInteger.nullable(),
    cohort_size: positiveInteger.nullable(),
    percentile: z.number().min(0).max(100),
  })
  .superRefine((value, ctx) => {
    if ((value.position === null) !== (value.cohort_size === null)) {
      ctx.addIssue({ code: 'custom', message: '排名与总人数应同时提供或同时为空。' })
    }
    if (value.position !== null && value.cohort_size !== null) {
      const expected = (value.position / value.cohort_size) * 100
      if (value.position > value.cohort_size || Math.abs(expected - value.percentile) > 0.000051) {
        ctx.addIssue({ code: 'custom', message: '排名、总人数和百分位不一致。' })
      }
    }
  })

export const rankingFact = factRecord.extend({
  category: z.literal('academic'),
  fact_key: z.literal('gpa.rank'),
  value: rankValue,
  status: z.literal('active'),
  version_status: z.literal('confirmed'),
})
export const rankingSaveInput = z.strictObject({
  value: z
    .strictObject({ position: positiveInteger, cohort_size: positiveInteger })
    .refine((value) => value.position <= value.cohort_size, '排名不能超过总人数。'),
  scope: z.string().trim().max(200).nullable(),
  valid_from: z.iso.date().nullable(),
})
export const rankingSaveResponse = factWriteResult.extend({
  fact: rankingFact.refine((fact) => fact.status === 'active', '保存结果须为当前有效版本。'),
})
export type RankingFact = z.infer<typeof rankingFact>
export type RankingSaveInput = z.infer<typeof rankingSaveInput>

export function sameRankingVersion(a: RankingFact | null, b: RankingFact | null) {
  return a === null || b === null
    ? a === b
    : a.fact_id === b.fact_id && a.version_no === b.version_no && a.value_hash === b.value_hash
}

export function assertSavedRanking(fact: RankingFact, input: RankingSaveInput) {
  if (
    fact.value.position !== input.value.position ||
    fact.value.cohort_size !== input.value.cohort_size ||
    fact.scope !== (input.scope?.trim() || null) ||
    fact.valid_from !== input.valid_from
  )
    throw new Error('保存响应与提交的排名不一致，请重新读取后核对。')
}
