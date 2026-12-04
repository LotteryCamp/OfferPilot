import { z } from 'zod'

const milestoneDateFormatter = new Intl.DateTimeFormat('en-US', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

export function milestoneDate(value: string | null): string | null {
  if (!value) return null
  if (z.iso.date().safeParse(value).success) return value
  if (!z.iso.datetime({ offset: true }).safeParse(value).success) return null
  const parts = milestoneDateFormatter.formatToParts(new Date(value))
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((entry) => entry.type === type)?.value
  return `${part('year')}-${part('month')}-${part('day')}`
}
