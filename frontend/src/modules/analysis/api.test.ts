import { AxiosError, AxiosHeaders } from 'axios'
import { describe, expect, it } from 'vitest'
import { analysisError, analysisInput, isFactAccessGrantRejectedStart } from './api'

function failure(status: number, code: string) {
  return new AxiosError('请求被拒绝', 'ERR_BAD_REQUEST', undefined, undefined, {
    status,
    statusText: '',
    headers: {},
    config: { headers: new AxiosHeaders() },
    data: { error: { code } },
  })
}

describe('分析启动的临时授权拒绝', () => {
  it.each(['ECONNABORTED', 'ETIMEDOUT'])('前端等待超时 %s 提示读取已保存结果', (code) => {
    const message = analysisError(new AxiosError('timeout', code))
    expect(message).toContain('前端时限')
    expect(message).toContain('后端可能仍在执行')
    expect(message).toContain('刷新已保存结果')
  })
  it.each([502, 504])('HTTP %s 提示从持久化结果核对分析', (status) => {
    const error = failure(status, 'gateway_error')
    expect(isFactAccessGrantRejectedStart(error)).toBe(false)
    expect(analysisError(error)).toContain('后端可能仍在执行')
    expect(analysisError(error)).toContain('刷新已保存结果')
  })
  it('运行只发送分析字段与可选的临时同意标识', () => {
    const input = {
      source_urls: ['https://example.edu/notice'],
      publisher: '官方发布方',
      scope_year: 2027,
      operation_id: crypto.randomUUID(),
    }
    expect(analysisInput.parse(input)).toEqual(input)
    const withGrant = { ...input, fact_access_grant_id: crypto.randomUUID() }
    expect(analysisInput.parse(withGrant)).toEqual(withGrant)
    expect(analysisInput.safeParse({ ...input, unknown_field: crypto.randomUUID() }).success).toBe(
      false,
    )
  })
  it('临时同意失效或不存在意味着尚未创建运行', () => {
    expect(isFactAccessGrantRejectedStart(failure(422, 'fact_access_grant_invalid'))).toBe(true)
    expect(isFactAccessGrantRejectedStart(failure(404, 'fact_access_grant_not_found'))).toBe(true)
  })
  it.each([408, 429, 500])('HTTP %s 不能归为确定未创建', (status) => {
    expect(isFactAccessGrantRejectedStart(failure(status, 'fact_access_grant_invalid'))).toBe(false)
  })
  it('连接中断与其他业务错误继续保留原有处理', () => {
    expect(isFactAccessGrantRejectedStart(new AxiosError('连接中断'))).toBe(false)
    expect(isFactAccessGrantRejectedStart(failure(422, 'other_error'))).toBe(false)
    expect(isFactAccessGrantRejectedStart(new Error('响应校验失败'))).toBe(false)
  })
})
