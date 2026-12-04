import { describe, expect, it } from 'vitest'
import { createSseParser } from './sse'

describe('createSseParser', () => {
  it('parses complete event blocks', () => {
    const parser = createSseParser()
    const frames = parser.push('event: delta\ndata: {"text":"你好"}\n\n')
    expect(frames).toEqual([{ event: 'delta', data: '{"text":"你好"}' }])
  })

  it('buffers partial blocks across chunks', () => {
    const parser = createSseParser()
    expect(parser.push('event: del')).toEqual([])
    expect(parser.push('ta\ndata: {"text":')).toEqual([])
    expect(parser.push('"继续"}\n\n')).toEqual([{ event: 'delta', data: '{"text":"继续"}' }])
  })

  it('accepts CRLF framing split across chunks', () => {
    const parser = createSseParser()
    parser.push('event: turn_start\r')
    const frames = parser.push('\ndata: {"turn_id":"t"}\r\n\r\n')
    expect(frames).toEqual([{ event: 'turn_start', data: '{"turn_id":"t"}' }])
  })

  it('joins multi-line data and ignores comments and retry fields', () => {
    const parser = createSseParser()
    const frames = parser.push(
      ': ping\nretry: 3000\nevent: error\ndata: {"code":"x",\ndata: "message":"y"}\n\n',
    )
    expect(frames).toEqual([{ event: 'error', data: '{"code":"x",\n"message":"y"}' }])
  })

  it('flushes a trailing block without a blank line', () => {
    const parser = createSseParser()
    parser.push('event: turn_end\ndata: {}')
    expect(parser.flush()).toEqual([{ event: 'turn_end', data: '{}' }])
    expect(parser.flush()).toEqual([])
  })

  it('keeps event ids when present', () => {
    const parser = createSseParser()
    expect(parser.push('id: 12\nevent: delta\ndata: {}\n\n')).toEqual([
      { id: '12', event: 'delta', data: '{}' },
    ])
  })
})
