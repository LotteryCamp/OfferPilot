import type { AssistantEvent } from './contracts'
import { parseAssistantEvent } from './contracts'
import { createSseParser, type SseFrame } from './sse'

export class AssistantApiError extends Error {
  readonly status: number
  readonly code: string
  readonly next?: string | null
  readonly details?: unknown

  constructor(
    status: number,
    code: string,
    message: string,
    next?: string | null,
    details?: unknown,
  ) {
    super(message)
    this.name = 'AssistantApiError'
    this.status = status
    this.code = code
    this.next = next
    this.details = details
  }
}

export async function streamAssistant(
  path: string,
  body: unknown,
  onEvent: (event: AssistantEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${apiBase()}${path}`, {
    method: 'POST',
    credentials: 'include',
    headers: {
      Accept: 'text/event-stream',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
    signal,
  })
  if (!response.ok) throw await readError(response)
  if (!response.body) {
    throw new AssistantApiError(
      response.status,
      'chat_stream_unavailable',
      '浏览器未收到助手响应流',
    )
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  const parser = createSseParser()
  try {
    while (true) {
      const chunk = await reader.read()
      if (chunk.done) break
      emitFrames(parser.push(decoder.decode(chunk.value, { stream: true })), onEvent)
    }
    emitFrames(parser.flush(), onEvent)
  } finally {
    reader.releaseLock()
  }
}

function emitFrames(frames: SseFrame[], onEvent: (event: AssistantEvent) => void) {
  for (const frame of frames) {
    let data: unknown
    try {
      data = JSON.parse(frame.data)
    } catch {
      throw new AssistantApiError(200, 'invalid_event', '助手返回了无法解析的事件')
    }
    const event = parseAssistantEvent(frame.event, data)
    if (event) onEvent(event)
  }
}

async function readError(response: Response): Promise<AssistantApiError> {
  let payload: unknown
  try {
    payload = await response.json()
  } catch {
    payload = null
  }
  const error = extractError(payload)
  return new AssistantApiError(
    response.status,
    error.code,
    error.message,
    error.next,
    error.details,
  )
}

function extractError(payload: unknown): {
  code: string
  message: string
  next?: string | null
  details?: unknown
} {
  if (payload && typeof payload === 'object' && 'error' in payload) {
    const error = (payload as { error?: unknown }).error
    if (error && typeof error === 'object') {
      const record = error as Record<string, unknown>
      return {
        code: typeof record.code === 'string' ? record.code : 'request_failed',
        message: typeof record.message === 'string' ? record.message : '助手请求失败，请稍后重试',
        next: typeof record.next_step === 'string' ? record.next_step : null,
        details: record.details,
      }
    }
  }
  return {
    code: 'request_failed',
    message: '助手请求失败，请稍后重试',
  }
}

function apiBase(): string {
  return import.meta.env.VITE_API_BASE_URL || '/api/v1'
}
