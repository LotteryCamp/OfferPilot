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

export interface TimelineDateGroup {
  date: string
  relativeDays: number
  entries: TimelineEntry[]
}

export interface TimelineSection {
  key: 'overdue' | 'today' | 'upcoming'
  label: string
  groups: TimelineDateGroup[]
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

export function groupTimeline(entries: TimelineEntry[], today: string): TimelineSection[] {
  const byDate = new Map<string, TimelineEntry[]>()
  for (const entry of entries) {
    const group = byDate.get(entry.date)
    if (group) group.push(entry)
    else byDate.set(entry.date, [entry])
  }
  const groups = [...byDate].map(([date, dayEntries]) => ({
    date,
    relativeDays: timelineDays(date, today),
    entries: dayEntries.sort(compareEntries),
  }))
  const overdue = groups
    .filter((group) => group.relativeDays < 0)
    .sort((left, right) => right.date.localeCompare(left.date))
  const todayGroup = groups.filter((group) => group.relativeDays === 0)
  const upcoming = groups
    .filter((group) => group.relativeDays > 0)
    .sort((left, right) => left.date.localeCompare(right.date))
  return [
    ...(overdue.length ? [{ key: 'overdue' as const, label: '已逾期', groups: overdue }] : []),
    ...(todayGroup.length ? [{ key: 'today' as const, label: '今天', groups: todayGroup }] : []),
    ...(upcoming.length ? [{ key: 'upcoming' as const, label: '接下来', groups: upcoming }] : []),
  ]
}
