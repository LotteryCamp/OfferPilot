import axios from 'axios'
import { z } from 'zod'
import { http } from '../../shared/http'
import {
  factAccessGrantCancelResponse,
  factAccessGrantResponse,
  factAccessState,
  factAccessToggleResponse,
} from './factAccessContracts'

const path = '/model-fact-access'
const grantsPath = '/model-fact-access-grants'

export async function readFactAccess(signal: AbortSignal) {
  const response = await http.get<unknown>(path, { signal })
  return factAccessState.parse(response.data)
}

export async function setFactAccess(enabled: boolean, signal: AbortSignal) {
  const response = await http.put<unknown>(path, { enabled }, { signal })
  return factAccessToggleResponse.parse(response.data)
}

export async function createFactAccessGrant(
  operationRef: string,
  signal: AbortSignal,
  operationType: 'agent_run' | 'material_draft' = 'agent_run',
  factIds: string[] = [],
) {
  const response = await http.post<unknown>(
    grantsPath,
    {
      operation_type: operationType,
      operation_ref: z.uuid().parse(operationRef),
      ...(operationType === 'material_draft'
        ? { fact_ids: factIds.map((id) => z.uuid().parse(id)) }
        : {}),
    },
    { signal },
  )
  const result = factAccessGrantResponse.parse(response.data)
  if (
    result.grant.status !== 'active' ||
    result.grant.bound_operation_id !== null ||
    result.grant.operation_type !== operationType ||
    result.grant.operation_ref !== operationRef
  )
    throw new Error('临时同意响应与本次操作不一致，请重新核对。')
  return result.grant
}

export async function cancelFactAccessGrant(grantId: string, signal: AbortSignal) {
  const response = await http.delete<unknown>(`${grantsPath}/${z.uuid().parse(grantId)}`, {
    signal,
  })
  const result = factAccessGrantCancelResponse.parse(response.data)
  if (result.grant.grant_id !== grantId) throw new Error('撤回响应与本次临时同意不一致')
  return result.grant
}

export function factAccessError(cause: unknown) {
  if (axios.isAxiosError(cause)) {
    const parsed = z
      .object({ error: z.object({ message: z.string(), next: z.string().optional() }) })
      .safeParse(cause.response?.data)
    if (parsed.success && cause.response && cause.response.status < 500)
      return [parsed.data.error.message, parsed.data.error.next].filter(Boolean).join('；')
    return '事实访问授权服务暂不可用，请重新读取核对。'
  }
  if (cause instanceof z.ZodError) return '授权响应不符合约定，请重新读取并联系后端核对。'
  return cause instanceof Error ? cause.message : '授权操作未完成，请重新读取。'
}
