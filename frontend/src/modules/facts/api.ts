import axios from 'axios'
import { z } from 'zod'
import { http } from '../../shared/http'
import type { Fact, FactWriteBody, FactWriteResult } from './contracts'
import { factListResponse, factWriteResult, type FactCategory } from './contracts'

function path(factId?: string) {
  return factId ? `/facts/${z.uuid().parse(factId)}` : '/facts'
}

export async function listFacts(
  category: FactCategory | null,
  signal: AbortSignal,
): Promise<Fact[]> {
  const response = await http.get<unknown>(path(), {
    signal,
    params: category ? { category } : undefined,
  })
  return factListResponse.parse(response.data).facts
}

export async function createFact(
  body: FactWriteBody,
  signal: AbortSignal,
): Promise<FactWriteResult> {
  const response = await http.post<unknown>(path(), body, { signal })
  return factWriteResult.parse(response.data)
}

export async function updateFact(
  factId: string,
  body: FactWriteBody,
  signal: AbortSignal,
): Promise<FactWriteResult> {
  const response = await http.put<unknown>(path(factId), body, { signal })
  return factWriteResult.parse(response.data)
}

export async function revokeFact(factId: string, signal: AbortSignal): Promise<FactWriteResult> {
  const response = await http.delete<unknown>(path(factId), { signal })
  return factWriteResult.parse(response.data)
}

export function factsError(cause: unknown) {
  if (axios.isAxiosError(cause)) {
    const parsed = z
      .object({
        error: z.object({
          code: z.string(),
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
    return '暂时无法连接个人事实服务，请稍后重新读取。'
  }
  if (cause instanceof z.ZodError) return '事实响应不符合约定，请重新读取并联系后端核对。'
  return cause instanceof Error ? cause.message : '事实操作未完成，请重试。'
}
