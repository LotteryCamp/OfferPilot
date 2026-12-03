import type { Task } from '../plans/contracts'
import { milestoneDate } from './milestoneDate'
import type { Matter } from './types'

export type TimelineKind = 'official' | 'suggested'

export interface TimelineEntry {
  id: string
  date: string
  kind: TimelineKind
  title: string
  status: string
  matterId: string
  matterGoal: string
  value: string
}

export interface YearMonth {
  year: number
  month: number
}

export interface CalendarCell {
  date: string
  day: number
  inMonth: boolean
  overdue: boolean
  entries: TimelineEntry[]
}

const shanghaiDate = new Intl.DateTimeFormat('en-US', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
})

const shanghaiTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})

const shanghaiWeekday = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'UTC',
  weekday: 'short',
})

export function shanghaiToday(now = new Date()): string {
  const parts = shanghaiDate.formatToParts(now)
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((entry) => entry.type === type)?.value ?? ''
  return `${part('year')}-${part('month')}-${part('day')}`
}

export function timelineDays(date: string, today: string): number {
  const [year, month, day] = date.split('-').map(Number)
  const [todayYear, todayMonth, todayDay] = today.split('-').map(Number)
  return Math.round(
    (Date.UTC(year, month - 1, day) - Date.UTC(todayYear, todayMonth - 1, todayDay)) / 86_400_000,
  )
}

export function isOpenTask(task: Pick<Task, 'status'>): boolean {
  return task.status !== 'done' && task.status !== 'cancelled'
}

export function taskTimelineEntries(
  matter: Pick<Matter, 'id' | 'goal'>,
  tasks: Task[],
): TimelineEntry[] {
  return tasks.filter(isOpenTask).flatMap((task) => {
    const dates = [
      {
        kind: 'official' as const,
        value: task.official_deadline_at ?? task.official_deadline_date,
      },
      { kind: 'suggested' as const, value: task.suggested_date },
    ]
    return dates.flatMap(({ kind, value }) => {
      const date = milestoneDate(value)
      if (!value || !date) return []
      return [
        {
          id: `${task.id}-${kind}`,
          date,
          kind,
          title: task.title,
          status: task.status,
          matterId: matter.id,
          matterGoal: matter.goal,
          value,
        },
      ]
    })
  })
}

export function countUndatedTasks(tasks: Task[]): number {
  return tasks.filter(
    (task) =>
      isOpenTask(task) &&
      !milestoneDate(task.official_deadline_at ?? task.official_deadline_date) &&
      !milestoneDate(task.suggested_date),
  ).length
}

export function timelineTime(value: string): string | null {
  if (!value.includes('T')) return null
  const parsed = new Date(value)
  if (Number.isNaN(parsed.valueOf())) return null
  return shanghaiTime.format(parsed)
}

export function timelineDateLabel(date: string): { short: string; full: string } {
  const [year, month, day] = date.split('-').map(Number)
  const weekday = shanghaiWeekday.format(new Date(Date.UTC(year, month - 1, day)))
  return {
    short: `${String(month).padStart(2, '0')}.${String(day).padStart(2, '0')}`,
    full: `${year} 年 ${month} 月 ${day} 日 ${weekday}`,
  }
}

export function relativeDayLabel(days: number): string {
  if (days < 0) return `已逾期 ${Math.abs(days)} 天`
  if (days === 0) return '今天'
  if (days === 1) return '明天'
  return `剩 ${days} 天`
}

const kindOrder: Record<TimelineKind, number> = { official: 0, suggested: 1 }

function compareEntries(left: TimelineEntry, right: TimelineEntry) {
  return (
    kindOrder[left.kind] - kindOrder[right.kind] ||
    left.matterGoal.localeCompare(right.matterGoal, 'zh-Hans-CN') ||
    left.title.localeCompare(right.title, 'zh-Hans-CN')
  )
}

export function entriesByDate(entries: TimelineEntry[]): Map<string, TimelineEntry[]> {
  const byDate = new Map<string, TimelineEntry[]>()
  for (const entry of entries) {
    const group = byDate.get(entry.date)
    if (group) group.push(entry)
    else byDate.set(entry.date, [entry])
  }
  for (const group of byDate.values()) group.sort(compareEntries)
  return byDate
}

export function monthOf(date: string): YearMonth {
  const [year, month] = date.split('-').map(Number)
  return { year, month }
}

export function shiftMonth({ year, month }: YearMonth, delta: number): YearMonth {
  const shifted = new Date(Date.UTC(year, month - 1 + delta, 1))
  return { year: shifted.getUTCFullYear(), month: shifted.getUTCMonth() + 1 }
}

export function daysInMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate()
}

export function monthLabel({ year, month }: YearMonth): string {
  return `${year} 年 ${month} 月`
}

function isoDate(date: Date): string {
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}-${String(
    date.getUTCDate(),
  ).padStart(2, '0')}`
}

export function calendarCells(
  { year, month }: YearMonth,
  byDate: Map<string, TimelineEntry[]>,
  today: string,
): CalendarCell[] {
  const first = new Date(Date.UTC(year, month - 1, 1))
  const offset = (first.getUTCDay() + 6) % 7
  const start = Date.UTC(year, month - 1, 1 - offset)
  return Array.from({ length: 42 }, (_, index) => {
    const current = new Date(start + index * 86_400_000)
    const date = isoDate(current)
    return {
      date,
      day: current.getUTCDate(),
      inMonth: current.getUTCFullYear() === year && current.getUTCMonth() + 1 === month,
      overdue: date < today,
      entries: byDate.get(date) ?? [],
    }
  })
}
