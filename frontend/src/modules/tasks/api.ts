import axios from 'axios'
import { z } from 'zod'
import { http } from '../../shared/http'
import { taskResponse } from '../plans/contracts'
import type { TaskStatusAction } from './status'

function checkedTasks(data: unknown, matterId: string) {
  const { tasks } = taskResponse.parse(data)
  if (tasks.some((task) => task.matter_id !== matterId))
    throw new Error('任务与当前事项不一致，已停止展示。')
  return tasks
}

export async function updateTaskStatus(
  matterId: string,
  taskId: string,
  status: TaskStatusAction,
  completionEvidence?: string,
) {
  const body: { status: TaskStatusAction; completion_evidence?: string } = { status }
  if (completionEvidence !== undefined) body.completion_evidence = completionEvidence
  const result = await http.patch<unknown>(`/matters/${matterId}/tasks/${taskId}`, body)
  return checkedTasks(result.data, matterId)
}

export async function restoreTask(matterId: string, taskId: string) {
  const result = await http.post<unknown>(`/matters/${matterId}/tasks/${taskId}/restore`)
  return checkedTasks(result.data, matterId)
}

const errorBody = z.object({
  error: z.object({ code: z.string(), message: z.string(), next: z.string().optional() }),
})

export function taskError(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const parsed = errorBody.safeParse(error.response?.data)
    if (parsed.success)
      return [parsed.data.error.message, parsed.data.error.next].filter(Boolean).join('；')
    return '无法连接任务接口或服务暂不可用，请稍后重试。'
  }
  if (error instanceof z.ZodError) return '任务接口响应格式不符合约定，请联系后端核对。'
  return error instanceof Error ? error.message : '任务操作失败，请重试。'
}
