import { describe, expect, it } from 'vitest'
import type { Task } from '../plans/contracts'
import {
  blockedReason,
  canCancelTask,
  canCompleteTask,
  canRestoreTask,
  canStartTask,
  taskTagType,
} from './status'

const task = (status: string, dependsOn: string[] = []): Pick<Task, 'status' | 'depends_on'> => ({
  status,
  depends_on: dependsOn,
})

describe('task actions', () => {
  it('starts only ready tasks and completes only running tasks', () => {
    expect(canStartTask(task('ready'))).toBe(true)
    expect(canStartTask(task('blocked'))).toBe(false)
    expect(canStartTask(task('in_progress'))).toBe(false)
    expect(canCompleteTask(task('in_progress'))).toBe(true)
    expect(canCompleteTask(task('ready'))).toBe(false)
    expect(canCompleteTask(task('done'))).toBe(false)
  })

  it('allows cancelling non-terminal tasks', () => {
    expect(canCancelTask(task('ready'))).toBe(true)
    expect(canCancelTask(task('blocked'))).toBe(true)
    expect(canCancelTask(task('in_progress'))).toBe(true)
    expect(canCancelTask(task('done'))).toBe(false)
    expect(canCancelTask(task('cancelled'))).toBe(false)
  })

  it('restores only cancelled tasks', () => {
    expect(canRestoreTask(task('cancelled'))).toBe(true)
    expect(canRestoreTask(task('ready'))).toBe(false)
    expect(canRestoreTask(task('blocked'))).toBe(false)
    expect(canRestoreTask(task('in_progress'))).toBe(false)
    expect(canRestoreTask(task('done'))).toBe(false)
  })

  it('maps statuses to tag types', () => {
    expect(taskTagType('ready')).toBe('success')
    expect(taskTagType('done')).toBe('success')
    expect(taskTagType('in_progress')).toBe('primary')
    expect(taskTagType('blocked')).toBe('warning')
    expect(taskTagType('cancelled')).toBe('danger')
    expect(taskTagType('pending')).toBe('info')
  })
})

describe('blocked reason', () => {
  const dependencies = new Map([
    ['done', task('done')],
    ['running', task('in_progress')],
    ['cancelled', task('cancelled')],
  ])

  it('explains cancelled and incomplete dependencies', () => {
    expect(blockedReason(task('blocked', ['running']), dependencies)).toContain('完成全部前置任务')
    expect(blockedReason(task('blocked', ['cancelled']), dependencies)).toContain('前置任务已取消')
  })

  it('reports missing dependencies before other reasons', () => {
    expect(blockedReason(task('blocked', ['missing']), dependencies)).toContain('未返回')
    expect(blockedReason(task('blocked', ['missing', 'cancelled']), dependencies)).toContain(
      '未返回',
    )
  })

  it('has no reason outside blocked tasks', () => {
    expect(blockedReason(task('ready', ['running']), dependencies)).toBe('')
    expect(blockedReason(task('blocked'), dependencies)).toContain('前置条件尚未满足')
  })
})
