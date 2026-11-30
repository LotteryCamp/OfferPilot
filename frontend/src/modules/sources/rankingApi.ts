import axios from 'axios'
import { z } from 'zod'
import { createFact, factsError, listFacts, updateFact } from '../facts/api'
import type { FactWriteBody } from '../facts/contracts'
import {
  assertSavedRanking,
  rankingFact,
  rankingSaveInput,
  rankingSaveResponse,
} from './rankingFacts'
import type { RankingFact, RankingSaveInput } from './rankingFacts'

export async function readRanking(signal: AbortSignal) {
  const facts = await listFacts('academic', signal)
  const matches = facts.filter((fact) => fact.fact_key === 'gpa.rank')
  if (matches.length > 1) throw new Error('成绩排名记录不唯一，已停止展示和提交。')
  return matches[0] ? rankingFact.parse(matches[0]) : null
}

export async function saveRanking(
  current: RankingFact | null,
  input: RankingSaveInput,
  signal: AbortSignal,
) {
  const body = rankingSaveInput.parse(input)
  const payload: FactWriteBody = {
    category: 'academic',
    fact_key: 'gpa.rank',
    title: null,
    value: body.value,
    scope: body.scope?.trim() || null,
    valid_from: body.valid_from,
  }
  const result = current
    ? await updateFact(current.fact_id, payload, signal)
    : await createFact(payload, signal)
  const parsed = rankingSaveResponse.parse(result)
  assertSavedRanking(parsed.fact, body)
  return parsed
}

export function rankingError(cause: unknown) {
  if (axios.isAxiosError(cause)) {
    const parsed = z
      .object({
        error: z.object({
          message: z.string(),
          next: z.string().optional(),
          details: z
            .object({ issues: z.array(z.object({ message: z.string() })).optional() })
            .optional(),
        }),
      })
      .safeParse(cause.response?.data)
    if (parsed.success && cause.response && cause.response.status < 500)
      return [
        parsed.data.error.message,
        ...(parsed.data.error.details?.issues?.map((issue) => issue.message) ?? []),
        parsed.data.error.next,
      ]
        .filter(Boolean)
        .join('；')
    return '暂时无法连接排名服务，请重新读取后核对。'
  }
  if (cause instanceof z.ZodError) return factsError(cause)
  return cause instanceof Error ? cause.message : '排名操作未完成，请重试读取。'
}

export function rankingSaveMayHaveCommitted(cause: unknown) {
  if (!axios.isAxiosError(cause)) return true
  const status = cause.response?.status
  return status === undefined || status === 408 || status === 429 || status >= 500
}
