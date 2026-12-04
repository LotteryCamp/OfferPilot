import { describe, expect, it } from 'vitest'
import type { Task } from '../plans/contracts'
import {
  calendarCells,
  countUndatedTasks,
  daysInMonth,
  entriesByDate,
  monthLabel,
  monthOf,
  relativeDayLabel,
  shanghaiToday,
  shiftMonth,
  taskTimelineEntries,
  timelineDateLabel,
  timelineDays,
  timelineTime,
  type TimelineEntry,
} from './timeline'

const matter = {
  id: 'a0000000-0000-4000-8000-000000000001',
  goal: '推免资格申请',
}

function task(overrides: Partial<Task> & Pick<Task, 'id' | 'title'>): Task {
  return {
    matter_id: matter.id,
    plan_id: 'e0000000-0000-4000-8000-000000000001',
    plan_item_id: 'f0000000-0000-4000-8000-000000000001',
    status: 'pending',
    official_deadline_date: null,
    official_deadline_at: null,
    suggested_date: null,
    depends_on: [],
    completion_evidence: null,
    sources: [],
    ...overrides,
  }
}

function entry(id: string, date: string, kind: TimelineEntry['kind'] = 'official'): TimelineEntry {
  return {
    id,
    date,
    kind,
    title: id,
    status: 'pending',
    matterId: matter.id,
    matterGoal: matter.goal,
    value: date,
  }
}

describe('shanghaiToday', () => {
  it('uses the Beijing date across the UTC boundary', () => {
    expect(shanghaiToday(new Date('2026-09-07T15:59:00Z'))).toBe('2026-09-07')
    expect(shanghaiToday(new Date('2026-09-07T16:00:00Z'))).toBe('2026-09-08')
    expect(shanghaiToday(new Date('2026-12-31T16:30:00Z'))).toBe('2027-01-01')
  })
})

describe('timelineDays', () => {
  it('counts calendar days without timezone drift', () => {
    expect(timelineDays('2026-09-08', '2026-09-08')).toBe(0)
    expect(timelineDays('2026-09-10', '2026-09-08')).toBe(2)
    expect(timelineDays('2026-09-07', '2026-09-08')).toBe(-1)
    expect(timelineDays('2027-01-01', '2026-12-31')).toBe(1)
  })
})

describe('taskTimelineEntries', () => {
  it('collects official and suggested dates for open tasks', () => {
    const entries = taskTimelineEntries(matter, [
      task({
        id: '10000000-0000-4000-8000-000000000001',
        title: '提交申请表',
        official_deadline_at: '2026-09-10T07:00:00Z',
        official_deadline_date: '2026-09-10',
        suggested_date: '2026-09-09',
      }),
    ])
    expect(entries.map((current) => [current.kind, current.date])).toEqual([
      ['official', '2026-09-10'],
      ['suggested', '2026-09-09'],
    ])
    expect(entries.every((current) => current.matterGoal === matter.goal)).toBe(true)
  })

  it('skips completed and cancelled tasks', () => {
    const entries = taskTimelineEntries(matter, [
      task({
        id: '10000000-0000-4000-8000-000000000002',
        title: '已完成任务',
        status: 'done',
        official_deadline_date: '2026-09-10',
      }),
      task({
        id: '10000000-0000-4000-8000-000000000003',
        title: '已取消任务',
        status: 'cancelled',
        suggested_date: '2026-09-09',
      }),
    ])
    expect(entries).toEqual([])
  })

  it('omits invalid dates and counts the task as undated', () => {
    const tasks = [
      task({
        id: '10000000-0000-4000-8000-000000000004',
        title: '日期待补',
        official_deadline_date: '2026-02-30',
      }),
    ]
    expect(taskTimelineEntries(matter, tasks)).toEqual([])
    expect(countUndatedTasks(tasks)).toBe(1)
  })
})

describe('entriesByDate', () => {
  it('groups entries by date and orders official deadlines first', () => {
    const byDate = entriesByDate([
      entry('suggested', '2026-09-10', 'suggested'),
      entry('official', '2026-09-10'),
      entry('other', '2026-09-09'),
    ])
    expect([...byDate.keys()]).toEqual(['2026-09-10', '2026-09-09'])
    expect(byDate.get('2026-09-10')?.map((current) => current.id)).toEqual([
      'official',
      'suggested',
    ])
  })
})

describe('calendar month helpers', () => {
  it('reads, shifts and labels months across years', () => {
    expect(monthOf('2026-12-04')).toEqual({ year: 2026, month: 12 })
    expect(shiftMonth({ year: 2026, month: 12 }, 1)).toEqual({ year: 2027, month: 1 })
    expect(shiftMonth({ year: 2026, month: 1 }, -1)).toEqual({ year: 2025, month: 12 })
    expect(monthLabel({ year: 2026, month: 12 })).toBe('2026 年 12 月')
    expect(daysInMonth(2024, 2)).toBe(29)
    expect(daysInMonth(2026, 2)).toBe(28)
  })

  it('builds a six-week Monday-first grid with muted past dates', () => {
    const byDate = entriesByDate([
      entry('today-entry', '2026-12-04'),
      entry('past-entry', '2026-12-03'),
    ])
    const cells = calendarCells({ year: 2026, month: 12 }, byDate, '2026-12-04')
    expect(cells).toHaveLength(42)
    expect(cells[0]!.date).toBe('2026-11-30')
    expect(cells[0]!.inMonth).toBe(false)
    expect(cells[0]!.overdue).toBe(true)
    expect(cells[4]!.date).toBe('2026-12-04')
    expect(cells[4]!.overdue).toBe(false)
    expect(cells[4]!.entries.map((current) => current.id)).toEqual(['today-entry'])
    expect(cells[3]!.overdue).toBe(true)
    expect(cells[31]!.date).toBe('2026-12-31')
    expect(cells[32]!.date).toBe('2027-01-01')
    expect(cells[32]!.inMonth).toBe(false)
  })
})

describe('labels', () => {
  it('formats dates and relative days', () => {
    expect(timelineDateLabel('2026-09-10').short).toBe('09.10')
    expect(timelineDateLabel('2026-09-10').full).toContain('2026 年 9 月 10 日')
    expect(relativeDayLabel(-2)).toBe('已逾期 2 天')
    expect(relativeDayLabel(0)).toBe('今天')
    expect(relativeDayLabel(1)).toBe('明天')
    expect(relativeDayLabel(5)).toBe('剩 5 天')
  })

  it('shows Beijing time only for datetime values', () => {
    expect(timelineTime('2026-09-10T07:00:00Z')).toBe('15:00')
    expect(timelineTime('2026-09-10')).toBeNull()
  })
})
