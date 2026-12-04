import type { ChatAction } from './contracts'

const TOOL_LABELS: Record<string, string> = {
  list_matters: '读取事项列表',
  get_matter: '读取事项详情',
  list_tasks: '读取任务清单',
  list_sources: '读取来源与要求',
  list_plans: '读取候选计划',
  get_plan: '读取候选计划详情',
  list_materials: '读取材料列表',
  get_material: '读取材料详情',
  get_material_version: '读取材料正文',
  list_facts: '读取个人事实',
  get_fact: '读取个人事实详情',
  get_agent_run: '读取分析结果',
  list_source_discoveries: '读取来源检索记录',
  get_source_discovery: '读取来源检索详情',
  get_fact_access: '读取授权状态',
  create_matter: '创建事项',
  update_task_status: '更新任务状态',
  restore_task: '恢复任务',
  read_source_url: '读取并登记来源',
  start_agent_run: '发起事项分析',
  confirm_agent_run: '确认分析结果',
  reject_agent_run: '拒绝分析结果',
  cancel_agent_run: '取消分析',
  confirm_candidate_plan: '确认候选计划',
  reject_candidate_plan: '拒绝候选计划',
  create_fact: '新增个人事实',
  update_fact: '更新个人事实',
  revoke_fact: '停用个人事实',
  create_material: '创建材料',
  draft_material: '生成材料草稿',
  create_manual_material_version: '保存材料版本',
  update_material_block: '修改材料区块',
  finalize_material: '定稿材料',
  export_material: '导出材料',
  cancel_material_draft: '取消材料草稿',
  start_source_discovery: '检索公开来源',
  set_source_patrol: '设置来源巡检',
}

const ARGUMENT_LABELS: Record<string, string> = {
  goal: '目标',
  type_code: '事项类型',
  scope_year: '年度',
  scope_attrs: '适用范围',
  matter_id: '事项',
  task_id: '任务',
  status: '状态',
  completion_evidence: '完成证据',
  plan_id: '候选计划',
  run_id: '运行',
  source_urls: '来源链接',
  auto_discover: '自动检索',
  discovery_keywords: '检索关键词',
  url: '链接',
  publisher: '发布单位',
  scope: '适用范围',
  title: '标题',
  category: '类别',
  fact_key: '事实键',
  fact_id: '个人事实',
  value: '取值',
  material_id: '材料',
  material_type: '材料类型',
  version_id: '材料版本',
  block_id: '区块',
  text: '文本',
  decision: '决定',
  authors: '作者',
  contributors: '贡献者',
  contribution_confirmed: '贡献确认',
  enabled: '启用',
  keywords: '关键词',
  instruction: '写作要求',
  fact_ids: '使用的事实',
  base_version_id: '基础版本',
  block_ids: '区块',
  draft_operation_id: '草稿操作',
}

export function toolLabel(name: string): string {
  return TOOL_LABELS[name] ?? name
}

export function toolResultSummary(content: string): string {
  let value: unknown
  try {
    value = JSON.parse(content)
  } catch {
    return '已返回结果'
  }
  if (!value || typeof value !== 'object') return '已完成'
  const record = value as Record<string, unknown>
  const error = record.error
  if (error && typeof error === 'object') {
    const message = (error as Record<string, unknown>).message
    if (typeof message === 'string' && message.trim()) return message
    return '工具执行失败'
  }
  const status = record.status
  if (status === 'awaiting_confirmation') return '等待确认后执行'
  if (status === 'rejected') return '已拒绝执行'
  if (status === 'succeeded') return '已完成'
  if (status === 'failed') return '执行失败'

  const counts: Array<[string, string]> = [
    ['matters', '个事项'],
    ['tasks', '项任务'],
    ['sources', '条来源'],
    ['requirements', '条要求'],
    ['plans', '份候选计划'],
    ['materials', '份材料'],
    ['facts', '条个人事实'],
    ['runs', '次检索'],
    ['items', '个候选项'],
    ['blocks', '个区块'],
    ['versions', '个版本'],
  ]
  for (const [key, unit] of counts) {
    const list = record[key]
    if (Array.isArray(list)) return `共 ${list.length} ${unit}`
  }
  const matter = record.matter
  if (matter && typeof matter === 'object') {
    const goal = (matter as Record<string, unknown>).goal
    if (typeof goal === 'string' && goal.trim()) return `事项「${goal}」`
    return '已读取事项'
  }
  const run = record.run
  if (run && typeof run === 'object') return '已读取分析运行'
  return '已完成'
}

export function actionFields(action: ChatAction): Array<{ label: string; value: string }> {
  return Object.entries(action.arguments)
    .slice(0, 8)
    .map(([key, value]) => ({
      label: ARGUMENT_LABELS[key] ?? key,
      value: formatValue(value),
    }))
}

export function actionResultSummary(action: ChatAction): string {
  if (action.status === 'succeeded') {
    const result = action.result
    if (result && typeof result === 'object') {
      const record = result as Record<string, unknown>
      const matter = record.matter
      if (matter && typeof matter === 'object') {
        const goal = (matter as Record<string, unknown>).goal
        if (typeof goal === 'string' && goal.trim()) return `已创建事项「${goal}」`
      }
      if (Array.isArray(record.tasks)) return `已生成 ${record.tasks.length} 项任务`
      if (record.run && typeof record.run === 'object') return '已开始分析运行'
    }
    return '已完成'
  }
  if (action.status === 'rejected') return '已拒绝执行'
  if (action.status === 'executing') return '正在执行…'
  if (action.status === 'failed') return actionError(action.error) ?? '执行失败'
  return ''
}

export function actionError(error: Record<string, unknown> | null): string | null {
  if (!error) return null
  const message = error.message
  return typeof message === 'string' && message.trim() ? message : '执行失败'
}

export function formatTime(value: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'string') return truncate(value, 160)
  if (typeof value === 'number') return String(value)
  if (Array.isArray(value)) {
    return truncate(value.map((item) => formatValue(item)).join('、'), 160)
  }
  if (typeof value === 'object') return truncate(JSON.stringify(value), 160)
  return String(value)
}

function truncate(value: string, limit: number): string {
  if (value.length <= limit) return value
  return `${value.slice(0, limit - 1)}…`
}
