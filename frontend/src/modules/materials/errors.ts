import axios from 'axios'
import { z } from 'zod'

const errorBody = z.object({
  error: z.object({
    code: z.string(),
    message: z.string(),
    details: z
      .object({
        declared_types: z.array(z.unknown()).optional(),
        block_ids: z.array(z.string()).optional(),
        fact_keys: z.array(z.string()).optional(),
        code: z.string().optional(),
        retryable: z.boolean().optional(),
      })
      .optional(),
  }),
})

export function isOperationNotFound(cause: unknown) {
  if (!axios.isAxiosError(cause) || cause.response?.status !== 404) return false
  const body = z.object({ error: z.object({ code: z.string() }) }).safeParse(cause.response.data)
  return body.success && body.data.error.code === 'material_operation_not_found'
}

function declaredTypeNames(details: z.infer<typeof errorBody>['error']['details']) {
  return (details?.declared_types ?? [])
    .map((entry) => (typeof entry === 'string' ? entry : (entry as { name?: string })?.name))
    .filter((name): name is string => Boolean(name))
}

export function describeMaterialFailure(cause: unknown) {
  if (cause instanceof z.ZodError) {
    return '材料响应与接口契约不一致，请重新读取或联系后端核对。'
  }
  if (!axios.isAxiosError(cause) || !cause.response) {
    return '暂时无法连接材料服务，请检查网络后重试。'
  }
  const status = cause.response.status
  const body = errorBody.safeParse(cause.response.data)
  const code = body.success ? body.data.error.code : undefined
  const message = body.success ? body.data.error.message : undefined
  if (status === 401) return '当前身份不可用，请重新连接有效会话。'
  if (status === 404) return '未找到该材料、版本或导出件，或当前身份无权访问。'
  if (status === 409) {
    if (code === 'material_exists') return '此材料类型在当前事项中已存在。'
    if (code === 'material_version_not_draft') return '该版本已定稿或冻结，不能继续编辑。'
    if (code === 'material_pending_blocks') return '仍有未处理的建议，请先逐块接受、拒绝或编辑。'
    if (code === 'material_missing_facts') return '仍有待补事实，请先补充后再定稿。'
    if (code === 'material_basis_changed') return '材料依据的事实已变化，请重新读取后再操作。'
    if (code === 'contribution_unconfirmed') return '请先确认作者与贡献信息。'
    if (code === 'material_version_conflict') return '材料在操作期间已变化，请重新读取后再试。'
    if (code === 'operation_cancelled') return '草拟已取消，未写入版本。'
    return '材料状态已变化，请重新读取后再操作。'
  }
  if (status === 422) {
    if (code === 'material_type_not_declared') {
      const names = declaredTypeNames(body.success ? body.data.error.details : undefined)
      return names.length
        ? `材料类型须为模板声明的类型：${names.join('、')}`
        : '材料类型不在模板声明范围内。'
    }
    if (code === 'material_block_has_no_suggestion') return '该区块没有可接受、拒绝或撤销的建议。'
    if (code === 'fact_access_required') return '需要事实访问授权才能草拟，请先在事实授权中开启。'
    if (code === 'fact_selection_invalid') return '所选事实不可用，请重新选择已确认且有效的事实。'
    return message ?? '提交信息未通过校验，请检查表单内容。'
  }
  if (status === 502) {
    if (
      code === 'material_draft_failed' &&
      body.success &&
      body.data.error.details?.code === 'model_not_configured'
    )
      return '模型服务尚未配置，请联系管理员配置后再草拟，或改用手工版本。'
    return '模型草拟未完成，请稍后重试或改用手工版本。'
  }
  if (status >= 500) return '材料服务暂时不可用，请稍后重试。'
  return message ?? '材料操作未完成，请重试。'
}
