import { describe, expect, it } from 'vitest'
import { parseAssistantEvent, parseConversationDetail, parseConversationList } from './contracts'

const CONVERSATION_ID = '11111111-1111-7111-8111-111111111111'
const MESSAGE_ID = '22222222-2222-7222-8222-222222222222'
const TURN_ID = '33333333-3333-7333-8333-333333333333'
const ACTION_ID = '44444444-4444-7444-8444-444444444444'

describe('assistant contracts', () => {
  it('parses a conversation detail with a tool action', () => {
    const detail = parseConversationDetail({
      conversation: {
        id: CONVERSATION_ID,
        context_matter_id: null,
        title: '新对话',
        created_at: '2026-09-09T09:00:00+00:00',
        updated_at: '2026-09-09T09:00:00+00:00',
        last_message_at: null,
      },
      messages: [
        {
          id: MESSAGE_ID,
          conversation_id: CONVERSATION_ID,
          turn_id: TURN_ID,
          seq: 1,
          role: 'tool',
          content: '{"status":"awaiting_confirmation"}',
          tool_calls: [],
          tool_call_id: 'call_1',
          tool_name: 'create_matter',
          status: 'awaiting_confirmation',
          error: null,
          created_at: '2026-09-09T09:00:00+00:00',
          action: {
            id: ACTION_ID,
            conversation_id: CONVERSATION_ID,
            assistant_message_id: MESSAGE_ID,
            tool_message_id: MESSAGE_ID,
            tool_call_id: 'call_1',
            tool_name: 'create_matter',
            arguments: { goal: '申请推免' },
            summary: '创建事项「申请推免」',
            status: 'pending',
            result: null,
            error: null,
            created_at: '2026-09-09T09:00:00+00:00',
            decided_at: null,
          },
        },
      ],
    })
    expect(detail.messages[0]?.action?.summary).toBe('创建事项「申请推免」')
  })

  it('parses conversation lists', () => {
    expect(
      parseConversationList({
        conversations: [
          {
            id: CONVERSATION_ID,
            context_matter_id: null,
            title: '对话',
            created_at: '2026-09-09T09:00:00+00:00',
            updated_at: '2026-09-09T09:00:00+00:00',
            last_message_at: null,
          },
        ],
      }),
    ).toHaveLength(1)
  })

  it('parses each streaming event', () => {
    const turn = parseAssistantEvent('turn_start', {
      conversation_id: CONVERSATION_ID,
      turn_id: TURN_ID,
      user_message_id: MESSAGE_ID,
    })
    expect(turn?.type).toBe('turn_start')

    const delta = parseAssistantEvent('delta', { message_id: MESSAGE_ID, text: '你好' })
    expect(delta).toEqual({ type: 'delta', data: { message_id: MESSAGE_ID, text: '你好' } })

    const tool = parseAssistantEvent('tool_result', {
      message_id: MESSAGE_ID,
      call_id: 'call_1',
      tool_name: 'list_tasks',
      status: 'complete',
      result: { tasks: [] },
    })
    expect(tool?.type).toBe('tool_result')

    const action = parseAssistantEvent('action_required', {
      message_id: MESSAGE_ID,
      call_id: 'call_1',
      action: {
        id: ACTION_ID,
        conversation_id: CONVERSATION_ID,
        assistant_message_id: MESSAGE_ID,
        tool_message_id: MESSAGE_ID,
        tool_call_id: 'call_1',
        tool_name: 'create_matter',
        arguments: {},
        summary: '创建事项',
        status: 'pending',
        result: null,
        error: null,
        created_at: '2026-09-09T09:00:00+00:00',
        decided_at: null,
      },
    })
    expect(action?.type).toBe('action_required')
  })

  it('ignores unknown events and rejects malformed known events', () => {
    expect(parseAssistantEvent('heartbeat', { ts: 1 })).toBeNull()
    expect(() => parseAssistantEvent('delta', { text: '缺少编号' })).toThrow(
      '助手事件 delta 数据格式异常',
    )
  })
})
