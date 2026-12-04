import { AxiosError } from 'axios'
import type { InternalAxiosRequestConfig } from 'axios'
import { describe, expect, it } from 'vitest'
import {
  addDiscoveryKeyword,
  discoveryDecisionLabels,
  discoveryError,
  discoveryRunSchema,
  discoveryStat,
  discoveryStatusLabels,
  isActiveDiscovery,
  normalizeDiscoveryKeyword,
} from './discovery'

const matterId = 'a0000000-0000-4000-8000-000000000001'
const runId = 'c0000000-0000-4000-8000-000000000001'
const sourceId = 'b0000000-0000-4000-8000-000000000001'

const runPayload = {
  id: runId,
  matter_id: matterId,
  trigger: 'user',
  status: 'succeeded',
  queries: [{ text: '福州大学 计算机学院 2027 推免 通知', source: 'structured' }],
  provider: 'mixed',
  stats: {
    keywords: ['计算机学院'],
    queries: 3,
    candidates: 6,
    registered: 2,
    rejected: 3,
    read_failed: 1,
  },
  error: null,
  created_at: '2026-12-04T10:00:00+08:00',
  started_at: '2026-12-04T10:00:02+08:00',
  finished_at: '2026-12-04T10:00:41+08:00',
  items: [
    {
      id: 'd0000000-0000-4000-8000-000000000001',
      provider: 'crawler',
      rank: 1,
      url: 'https://cs.example.edu.cn/tzgg/2027.html',
      title: '2027 年推荐免试研究生工作通知',
      snippet: null,
      score: 11,
      decision: 'registered',
      reason: null,
      source_id: sourceId,
      snapshot_id: null,
      read_error_code: null,
      created_at: '2026-12-04T10:00:30+08:00',
    },
  ],
}

function apiError(status: number, data: unknown) {
  return new AxiosError(
    '请求失败',
    'ERR_BAD_RESPONSE',
    {} as InternalAxiosRequestConfig,
    {},
    {
      data,
      status,
      statusText: '',
      headers: {},
      config: {} as InternalAxiosRequestConfig,
    },
  )
}

describe('来源发现契约', () => {
  it('解析运行、查询、统计与候选处置', () => {
    const run = discoveryRunSchema.parse(runPayload)
    expect(run.items[0]?.decision).toBe('registered')
    expect(run.items[0]?.source_id).toBe(sourceId)
    expect(discoveryStat(run, 'registered')).toBe(2)
    expect(discoveryStat(run, 'keywords')).toBe(0)
    expect(run.stats.keywords).toEqual(['计算机学院'])
  })

  it('列表响应缺少候选时按空列表处理', () => {
    const { items, ...summary } = runPayload
    expect(items).toHaveLength(1)
    expect(discoveryRunSchema.parse(summary).items).toEqual([])
  })

  it('拒绝未知状态、未知处置和无效候选标识', () => {
    expect(discoveryRunSchema.safeParse({ ...runPayload, status: 'done' }).success).toBe(false)
    expect(
      discoveryRunSchema.safeParse({
        ...runPayload,
        items: [{ ...runPayload.items[0], decision: 'accepted' }],
      }).success,
    ).toBe(false)
    expect(
      discoveryRunSchema.safeParse({
        ...runPayload,
        items: [{ ...runPayload.items[0], id: 'not-a-uuid' }],
      }).success,
    ).toBe(false)
  })

  it('区分进行中与已结束的运行', () => {
    expect(isActiveDiscovery('queued')).toBe(true)
    expect(isActiveDiscovery('running')).toBe(true)
    expect(isActiveDiscovery('partial')).toBe(false)
    expect(discoveryStatusLabels.partial).toBe('部分完成')
    expect(discoveryDecisionLabels.duplicate).toBe('已存在')
  })
})

describe('补充关键词', () => {
  it('合并空白并拒绝过长或控制字符', () => {
    expect(normalizeDiscoveryKeyword('  计算机   学院 ')).toBe('计算机 学院')
    expect(normalizeDiscoveryKeyword('')).toBeNull()
    expect(normalizeDiscoveryKeyword('x'.repeat(41))).toBeNull()
    expect(normalizeDiscoveryKeyword('计算机\u0000学院')).toBeNull()
  })

  it('去重并限制为 8 项', () => {
    expect(addDiscoveryKeyword(['计算机学院'], '计算机学院')).toEqual(['计算机学院'])
    expect(addDiscoveryKeyword(['计算机学院'], '推免')).toEqual(['计算机学院', '推免'])
    const full = Array.from({ length: 8 }, (_, index) => `关键词${index + 1}`)
    expect(addDiscoveryKeyword(full, '第九项')).toEqual(full)
  })
})

describe('发现错误提示', () => {
  it('按错误码提示已有运行、频率与队列状态', () => {
    expect(
      discoveryError(apiError(409, { error: { code: 'discovery_already_running' } })),
    ).toContain('已有查找任务')
    expect(discoveryError(apiError(429, { error: { code: 'discovery_rate_limited' } }))).toContain(
      '次数过多',
    )
    expect(
      discoveryError(apiError(503, { error: { code: 'discovery_queue_unavailable' } })),
    ).toContain('队列暂时不可用')
  })

  it('保留后端校验消息和后续步骤', () => {
    expect(
      discoveryError(
        apiError(422, {
          error: { code: 'validation_error', message: '关键词不合规', next: '修改后重试' },
        }),
      ),
    ).toBe('关键词不合规；修改后重试')
  })

  it('网络中断与响应格式异常时给出可重试提示', () => {
    expect(discoveryError(apiError(502, {}))).toContain('暂无法确认')
    expect(discoveryError(new Error('网络中断'))).toBe('网络中断')
  })
})
