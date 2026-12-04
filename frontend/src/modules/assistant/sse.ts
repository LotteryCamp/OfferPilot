export interface SseFrame {
  event: string
  data: string
  id?: string
}

export interface SseParser {
  push(chunk: string): SseFrame[]
  flush(): SseFrame[]
}

export function createSseParser(): SseParser {
  let buffer = ''

  function drain(final: boolean): SseFrame[] {
    buffer = buffer.replace(/\r\n/g, '\n')
    if (final) buffer = buffer.replace(/\r/g, '\n')
    const frames: SseFrame[] = []
    let boundary = buffer.indexOf('\n\n')
    while (boundary >= 0) {
      const block = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      const frame = parseBlock(block)
      if (frame) frames.push(frame)
      boundary = buffer.indexOf('\n\n')
    }
    return frames
  }

  return {
    push(chunk) {
      if (!chunk) return []
      buffer += chunk
      return drain(false)
    },
    flush() {
      const frames = drain(true)
      if (buffer.trim()) {
        const frame = parseBlock(buffer)
        if (frame) frames.push(frame)
      }
      buffer = ''
      return frames
    },
  }
}

function parseBlock(block: string): SseFrame | null {
  if (!block) return null
  let event = ''
  let id: string | undefined
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (!line || line.startsWith(':')) continue
    const separator = line.indexOf(':')
    const field = separator < 0 ? line : line.slice(0, separator)
    let value = separator < 0 ? '' : line.slice(separator + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') event = value
    else if (field === 'data') data.push(value)
    else if (field === 'id') id = value
  }
  if (!data.length && !event) return null
  return {
    event: event || 'message',
    data: data.join('\n'),
    ...(id === undefined ? {} : { id }),
  }
}
