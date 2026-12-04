import { AxiosError, AxiosHeaders } from 'axios'
import { describe, expect, it } from 'vitest'
import { describeMaterialFailure } from '../../src/modules/materials/errors'

function responseError(status: number, code: string, details?: unknown) {
  return new AxiosError('HTTP error', AxiosError.ERR_BAD_REQUEST, undefined, undefined, {
    status,
    statusText: '',
    data: { error: { code, message: '材料操作反馈', details } },
    headers: new AxiosHeaders(),
    config: { headers: new AxiosHeaders() },
  })
}

describe('材料错误响应解释', () => {
  it.each([
    [401, 'authentication_required', '当前身份不可用，请重新连接有效会话。'],
    [404, 'material_not_found', '未找到该材料、版本或导出件，或当前身份无权访问。'],
    [409, 'material_exists', '此材料类型在当前事项中已存在。'],
    [409, 'material_pending_blocks', '仍有未处理的建议，请先逐块接受、拒绝或编辑。'],
    [409, 'material_missing_facts', '仍有待补事实，请先补充后再定稿。'],
    [409, 'contribution_unconfirmed', '请先确认作者与贡献信息。'],
    [422, 'material_block_has_no_suggestion', '该区块没有可接受、拒绝或撤销的建议。'],
    [422, 'fact_access_required', '需要事实访问授权才能草拟，请先在事实授权中开启。'],
  ])('保留 HTTP %s 与业务码 %s 的明确提示', (status, code, message) => {
    expect(describeMaterialFailure(responseError(status, code))).toBe(message)
  })

  it('材料类型未声明时列出模板声明的类型', () => {
    const failure = responseError(422, 'material_type_not_declared', {
      declared_types: ['个人陈述', { name: '推荐信' }],
    })
    expect(describeMaterialFailure(failure)).toBe('材料类型须为模板声明的类型：个人陈述、推荐信')
  })

  it('网络异常与响应无法核验有独立提示', () => {
    expect(describeMaterialFailure(new AxiosError('Network Error'))).toBe(
      '暂时无法连接材料服务，请检查网络后重试。',
    )
    expect(describeMaterialFailure(new Error('响应'))).toBe(
      '暂时无法连接材料服务，请检查网络后重试。',
    )
  })

  it('模型草拟失败时区分未配置与可重试', () => {
    expect(
      describeMaterialFailure(
        responseError(502, 'material_draft_failed', {
          code: 'model_not_configured',
          retryable: false,
        }),
      ),
    ).toBe('模型服务尚未配置，请联系管理员配置后再草拟，或改用手工版本。')
    expect(
      describeMaterialFailure(
        responseError(502, 'material_draft_failed', { code: 'model_error', retryable: true }),
      ),
    ).toBe('模型草拟未完成，请稍后重试或改用手工版本。')
  })
})
