import type { Task } from '../plans/contracts'

export type TaskStatusAction = 'in_progress' | 'done' | 'cancelled'
export type TaskAction = TaskStatusAction | 'restore'
export type TaskTagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'

type StatusTask = Pick<Task, 'status' | 'depends_on'>

export function canStartTask(task: Pick<Task, 'status'>): boolean {
  return task.status === 'ready'
}

export function canCompleteTask(task: Pick<Task, 'status'>): boolean {
  return task.status === 'in_progress'
}

export function canCancelTask(task: Pick<Task, 'status'>): boolean {
  return task.status === 'ready' || task.status === 'blocked' || task.status === 'in_progress'
}

export function canRestoreTask(task: Pick<Task, 'status'>): boolean {
  return task.status === 'cancelled'
}

export function taskTagType(status: string): TaskTagType {
  if (status === 'ready' || status === 'done') return 'success'
  if (status === 'in_progress') return 'primary'
  if (status === 'blocked') return 'warning'
  if (status === 'cancelled') return 'danger'
  return 'info'
}

export function blockedReason(
  task: StatusTask,
  tasksById: Map<string, Pick<Task, 'status'>>,
): string {
  if (task.status !== 'blocked') return ''
  if (task.depends_on.some((id) => !tasksById.has(id)))
    return '部分前置任务未返回，请重新读取核对。'
  const dependencies = task.depends_on.flatMap((id) => {
    const dependency = tasksById.get(id)
    return dependency ? [dependency] : []
  })
  if (dependencies.some((dependency) => dependency.status === 'cancelled'))
    return '前置任务已取消，本任务无法开始；可取消本任务或重新规划。'
  if (dependencies.some((dependency) => dependency.status !== 'done'))
    return '完成全部前置任务后，本任务会转为可开始。'
  return '前置条件尚未满足，暂时无法开始。'
}
