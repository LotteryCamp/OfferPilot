import axios from 'axios'
import { z } from 'zod'
import { http } from '../../shared/http'

export const DISCOVERY_KEYWORD_LIMIT = 8
export const DISCOVERY_KEYWORD_LENGTH = 40

export const discoveryStatusSchema = z.enum([
  'queued',
  'running',
  'succeeded',
  'partial',
  'failed',
  'interrupted',
])
export type DiscoveryStatus = z.infer<typeof discoveryStatusSchema>
export const discoveryTriggerSchema = z.enum(['user', 'matter_created', 'agent_run', 'patrol'])
export type DiscoveryTrigger = z.infer<typeof discoveryTriggerSchema>
export const discoveryDecisionSchema = z.enum([
  'registered',
  'rejected',
  'read_failed',
  'duplicate',
  'skipped',
])
export type DiscoveryDecision = z.infer<typeof discoveryDecisionSchema>

const discoveryQuerySchema = z.object({
  text: z.string(),
  source: z.string(),
})

export const discoveryItemSchema = z.object({
  id: z.uuid(),
  provider: z.enum(['bocha', 'serper', 'crawler']),
  rank: z.number().int(),
  url: z.string(),
  title: z.string().nullable(),
  snippet: z.string().nullable(),
  score: z.number().int().nullable(),
  decision: discoveryDecisionSchema,
  reason: z.string().nullable(),
  source_id: z.uuid().nullable(),
  snapshot_id: z.uuid().nullable(),
  read_error_code: z.string().nullable(),
  created_at: z.string(),
})
export type DiscoveryItem = z.infer<typeof discoveryItemSchema>

export const discoveryRunSchema = z.object({
  id: z.uuid(),
  matter_id: z.uuid(),
  trigger: discoveryTriggerSchema,
  status: discoveryStatusSchema,
  queries: z.array(discoveryQuerySchema).default([]),
  provider: z.enum(['bocha', 'serper', 'crawler', 'mixed']),
  stats: z.record(z.string(), z.unknown()).default({}),
  error: z.object({ code: z.string(), message: z.string() }).passthrough().nullable(),
  created_at: z.string(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
  items: z.array(discoveryItemSchema).default([]),
})
export type DiscoveryRun = z.infer<typeof discoveryRunSchema>

export const discoveryStartSchema = z.strictObject({
  operation_id: z.uuid(),
  keywords: z
    .array(z.string().trim().min(1).max(DISCOVERY_KEYWORD_LENGTH))
    .max(DISCOVERY_KEYWORD_LIMIT),
})
export type DiscoveryStartInput = z.infer<typeof discoveryStartSchema>

export const discoveryStatusLabels: Record<DiscoveryStatus, string> = {
  queued: '排队中',
  running: '查找中',
  succeeded: '已完成',
  partial: '部分完成',
  failed: '失败',
  interrupted: '已中断',
}

export const discoveryTriggerLabels: Record<DiscoveryTrigger, string> = {
  user: '手动查找',
  matter_created: '事项创建',
  agent_run: '运行补充',
  patrol: '定时巡检',
}

export const discoveryDecisionLabels: Record<DiscoveryDecision, string> = {
  registered: '已登记',
  rejected: '未采纳',
  read_failed: '读取失败',
  duplicate: '已存在',
  skipped: '已跳过',
}

export function isActiveDiscovery(status: DiscoveryStatus) {
  return status === 'queued' || status === 'running'
}

export function discoveryStat(run: DiscoveryRun, key: string) {
  const value = run.stats[key]
  return typeof value === 'number' ? value : 0
}

export function normalizeDiscoveryKeyword(raw: string) {
  const text = raw.trim().replace(/\s+/g, ' ')
  if (!text || text.length > DISCOVERY_KEYWORD_LENGTH) return null
  if ([...text].some((char) => char.charCodeAt(0) < 32 || char.charCodeAt(0) === 127)) return null
  return text
}

export function addDiscoveryKeyword(current: readonly string[], raw: string) {
  const keyword = normalizeDiscoveryKeyword(raw)
  if (!keyword || current.includes(keyword) || current.length >= DISCOVERY_KEYWORD_LIMIT)
    return [...current]
  return [...current, keyword]
}

export function discoveryError(cause: unknown) {
  if (cause instanceof z.ZodError) return '发现响应不符合约定，请刷新后重试。'
  if (axios.isAxiosError(cause)) {
    const status = cause.response?.status
    const code = cause.response?.data?.error?.code
    const messages: Record<string, string> = {
      discovery_already_running: '该事项已有查找任务在排队或执行中，请稍后查看结果。',
      discovery_rate_limited: '短时间内发起次数过多，请稍后再试。',
      discovery_queue_unavailable: '来源发现队列暂时不可用，请稍后重试。',
      discovery_run_not_found: '未找到这次查找运行，请刷新后重试。',
    }
    if (typeof code === 'string' && messages[code]) return messages[code]!
    const parsed = z
      .object({ error: z.object({ message: z.string(), next: z.string().optional() }) })
      .safeParse(cause.response?.data)
    if (parsed.success && status !== undefined && status < 500)
      return [parsed.data.error.message, parsed.data.error.next].filter(Boolean).join('；')
    if (status === undefined) return '暂时无法连接来源发现服务，请检查网络后重试。'
    return '查找结果暂无法确认，请刷新后核对。'
  }
  return cause instanceof Error ? cause.message : '查找结果暂无法确认。'
}

export async function startDiscovery(
  matterId: string,
  input: DiscoveryStartInput,
  signal: AbortSignal,
) {
  const response = await http.post<unknown>(
    `/matters/${matterId}/source-discoveries`,
    discoveryStartSchema.parse(input),
    { signal },
  )
  return readRun(response.data, matterId)
}

export async function readDiscoveries(matterId: string, signal: AbortSignal) {
  const response = await http.get<unknown>(`/matters/${matterId}/source-discoveries`, { signal })
  const { runs } = z.object({ runs: z.array(discoveryRunSchema) }).parse(response.data)
  if (runs.some((run) => run.matter_id !== matterId))
    throw new Error('返回的查找运行与当前事项不一致，已停止展示。')
  return runs
}

export async function readDiscovery(matterId: string, runId: string, signal: AbortSignal) {
  const response = await http.get<unknown>(
    `/matters/${matterId}/source-discoveries/${encodeURIComponent(runId)}`,
    { signal },
  )
  const run = readRun(response.data, matterId)
  if (run.id !== runId) throw new Error('返回的查找运行与请求不一致，已停止展示。')
  return run
}

export async function setPatrol(matterId: string, enabled: boolean, signal: AbortSignal) {
  const response = await http.put<unknown>(`/matters/${matterId}/patrol`, { enabled }, { signal })
  const result = z.object({ enabled: z.boolean() }).parse(response.data)
  if (result.enabled !== enabled) throw new Error('返回的巡检状态与请求不一致。')
  return result.enabled
}

function readRun(payload: unknown, matterId: string) {
  const { run } = z.object({ run: discoveryRunSchema }).parse(payload)
  if (run.matter_id !== matterId) throw new Error('返回的查找运行与当前事项不一致，已停止展示。')
  return run
}
