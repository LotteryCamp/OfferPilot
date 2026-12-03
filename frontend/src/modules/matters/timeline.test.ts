import { describe, expect, it } from 'vitest'
import type { Task } from '../plans/contracts'
import {
  countUndatedTasks,
  groupTimeline,
  relativeDayLabel,
  shanghaiToday,
  taskTimelineEntries,
  timelineDateLabel,
  timelineDays,
  timelineTime,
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
    sources: [],
    ...overrides,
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
    expect(entries.map((entry) => [entry.kind, entry.date])).toEqual([
      ['official', '2026-09-10'],
      ['suggested', '2026-09-09'],
    ])
    expect(entries.every((entry) => entry.matterGoal === matter.goal)).toBe(true)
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

describe('groupTimeline', () => {
  const entry = (id: string, date: string, kind: 'official' | 'suggested' = 'official') => ({
    id,
    date,
    kind,
    title: id,
    status: 'pending',
    matterId: matter.id,
    matterGoal: matter.goal,
    value: date,
  })

  it('splits overdue, today and upcoming dates', () => {
    const sections = groupTimeline(
      [
        entry('a', '2026-09-07'),
        entry('b', '2026-09-10'),
        entry('c', '2026-09-08'),
        entry('d', '2026-09-01'),
      ],
      '2026-09-08',
    )
    expect(sections.map((section) => section.key)).toEqual(['overdue', 'today', 'upcoming'])
    expect(sections[0]!.groups.map((group) => group.date)).toEqual(['2026-09-07', '2026-09-01'])
    expect(sections[1]!.groups.map((group) => group.date)).toEqual(['2026-09-08'])
    expect(sections[2]!.groups.map((group) => group.date)).toEqual(['2026-09-10'])
  })

  it('orders official deadlines before suggested preparation dates', () => {
    const [section] = groupTimeline(
      [entry('suggested', '2026-09-10', 'suggested'), entry('official', '2026-09-10')],
      '2026-09-08',
    )
    expect(section!.groups[0]!.entries.map((current) => current.id)).toEqual([
      'official',
      'suggested',
    ])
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
