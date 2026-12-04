import axios from 'axios'
import { z } from 'zod'
import { http } from '../../shared/http'
import type { Fact, FactWriteBody, FactWriteResult } from './contracts'
import {
  factDetailResponse,
  factDocumentUploadResponse,
  factListResponse,
  factWriteResult,
  type FactCategory,
  type FactDetail,
  type UploadedFactDocument,
} from './contracts'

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

export async function getFact(factId: string, signal: AbortSignal): Promise<FactDetail> {
  const response = await http.get<unknown>(path(factId), { signal })
  return factDetailResponse.parse(response.data)
}

export async function uploadFactDocument(
  file: File,
  signal: AbortSignal,
): Promise<UploadedFactDocument> {
  const form = new FormData()
  form.append('file', file)
  const response = await http.post<unknown>('/fact-documents', form, {
    signal,
    timeout: 120000,
  })
  return factDocumentUploadResponse.parse(response.data).document
}

export async function deleteFactDocument(documentId: string, signal: AbortSignal): Promise<void> {
  await http.delete(`/fact-documents/${z.uuid().parse(documentId)}`, { signal })
}

const factApiError = z.object({
  error: z.object({
    code: z.string(),
    message: z.string(),
    next: z.string().optional(),
    details: z.object({ issues: z.array(z.object({ message: z.string() })).optional() }).optional(),
  }),
})

function factErrorResponse(cause: unknown) {
  if (!axios.isAxiosError(cause) || !cause.response) return null
  const parsed = factApiError.safeParse(cause.response.data)
  return parsed.success && cause.response.status >= 400 && cause.response.status < 500
    ? { status: cause.response.status, ...parsed.data.error }
    : null
}

export function factWriteNeedsRead(cause: unknown) {
  const response = factErrorResponse(cause)
  return !response || [404, 409].includes(response.status)
}

export function factsError(cause: unknown) {
  if (axios.isAxiosError(cause)) {
    const response = factErrorResponse(cause)
    if (response)
      return [
        response.message,
        ...(response.details?.issues?.map((issue) => issue.message) ?? []),
        response.next,
      ]
        .filter(Boolean)
        .join('；')
    return '暂时无法连接个人事实服务，请稍后重新读取。'
  }
  if (cause instanceof z.ZodError) return '事实响应不符合约定，请重新读取并联系后端核对。'
  return cause instanceof Error ? cause.message : '事实操作未完成，请重试。'
}
