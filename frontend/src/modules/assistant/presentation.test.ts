import { describe, expect, it } from 'vitest'
import type { ChatAction } from './contracts'
import {
  actionError,
  actionFields,
  actionResultSummary,
  formatTime,
  toolLabel,
  toolResultSummary,
} from './presentation'

const ACTION_ID = '44444444-4444-7444-8444-444444444444'
const CONVERSATION_ID = '11111111-1111-7111-8111-111111111111'
const MESSAGE_ID = '22222222-2222-7222-8222-222222222222'

function action(overrides: Partial<ChatAction> = {}): ChatAction {
  return {
    id: ACTION_ID,
    conversation_id: CONVERSATION_ID,
    assistant_message_id: MESSAGE_ID,
    tool_message_id: MESSAGE_ID,
    tool_call_id: 'call_1',
    tool_name: 'update_task_status',
    arguments: { status: 'done', completion_evidence: '已提交' },
    summary: '将任务更新为 done',
    status: 'pending',
    result: null,
    error: null,
    created_at: '2026-09-09T09:00:00+00:00',
    decided_at: null,
    ...overrides,
  }
}

describe('assistant presentation', () => {
  it('labels known tools and falls back to the raw name', () => {
    expect(toolLabel('list_tasks')).toBe('读取任务清单')
    expect(toolLabel('custom_tool')).toBe('custom_tool')
  })

  it('summarizes tool results by collection or error', () => {
    expect(toolResultSummary('{"tasks":[{},{}]}')).toBe('共 2 项任务')
    expect(toolResultSummary('{"error":{"message":"未找到事项"}}')).toBe('未找到事项')
    expect(toolResultSummary('{"status":"awaiting_confirmation"}')).toBe('等待确认后执行')
    expect(toolResultSummary('not-json')).toBe('已返回结果')
  })

  it('formats action fields', () => {
    expect(actionFields(action())).toEqual([
      { label: '状态', value: 'done' },
      { label: '完成证据', value: '已提交' },
    ])
    expect(
      actionFields(
        action({
          arguments: { scope_attrs: { school: '福州大学' }, enabled: true, keywords: ['a', 'b'] },
        }),
      ),
    ).toEqual([
      { label: '适用范围', value: '{"school":"福州大学"}' },
      { label: '启用', value: '是' },
      { label: '关键词', value: 'a、b' },
    ])
  })

  it('describes action outcomes', () => {
    expect(actionResultSummary(action({ status: 'rejected' }))).toBe('已拒绝执行')
    expect(actionResultSummary(action({ status: 'executing' }))).toBe('正在执行…')
    expect(actionResultSummary(action({ status: 'failed', error: { message: '权限不足' } }))).toBe(
      '权限不足',
    )
    expect(
      actionResultSummary(
        action({
          status: 'succeeded',
          result: { matter: { goal: '申请推免' } },
        }),
      ),
    ).toBe('已创建事项「申请推免」')
    expect(actionError({ message: '权限不足' })).toBe('权限不足')
    expect(actionError(null)).toBeNull()
  })

  it('formats timestamps and tolerates invalid values', () => {
    expect(formatTime(null)).toBe('')
    expect(formatTime('not-a-date')).toBe('')
    expect(formatTime('2026-09-09T09:00:00+00:00')).not.toBe('')
  })
})
