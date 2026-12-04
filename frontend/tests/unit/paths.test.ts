import { describe, expect, it } from 'vitest'
import { matterPath } from '../../src/router/paths'

describe('事项路由路径', () => {
  const id = 'a0000000-0000-4000-8000-000000000001'

  it('支持工作区各分区路径，含材料写作台', () => {
    expect(matterPath(id, 'overview')).toBe(`/matters/${id}/overview`)
    expect(matterPath(id, 'sources')).toBe(`/matters/${id}/sources`)
    expect(matterPath(id, 'plan')).toBe(`/matters/${id}/plan`)
    expect(matterPath(id, 'tasks')).toBe(`/matters/${id}/tasks`)
    expect(matterPath(id, 'materials')).toBe(`/matters/${id}/materials`)
  })

  it('拒绝无效事项编号与未知分区', () => {
    expect(() => matterPath('not-a-uuid', 'overview')).toThrow()
    expect(() => matterPath(id, 'unknown')).toThrow()
  })
})
