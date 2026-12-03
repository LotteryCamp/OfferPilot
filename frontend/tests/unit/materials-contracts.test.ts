import { describe, expect, it } from 'vitest'
import {
  materialBlockSchema,
  materialSchema,
  versionDetailSchema,
} from '../../src/modules/materials/contracts'

const factRef = {
  fact_id: 'd0000000-0000-4000-8000-000000000001',
  fact_key: 'experience.research',
  version_no: 1,
  value_hash: 'b1e4c7d9a0f2c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3',
}

const material = {
  material_id: 'c0000000-0000-4000-8000-000000000001',
  matter_id: 'a0000000-0000-4000-8000-000000000001',
  material_type: '个人陈述',
  requirement: {
    requirement_id: 'b0000000-0000-4000-8000-000000000001',
    label: '个人陈述',
    obligation_nature: 'required',
  },
  current_version: {
    version_id: 'c0000000-0000-4000-8000-000000000002',
    version_no: 2,
    status: 'draft',
    is_current: true,
    block_count: 3,
    pending_block_count: 1,
    missing_fact_keys: [],
    stale_facts: [],
    created_at: '2026-09-09T01:00:00+00:00',
    finalized_at: null,
  },
  latest_final_version: null,
  versions: [],
  created_at: '2026-09-09T01:00:00+00:00',
}

describe('事项材料契约', () => {
  it('解析有效材料与当前版本摘要', () => {
    const parsed = materialSchema.safeParse(material)
    expect(parsed.success).toBe(true)
    if (parsed.success) {
      expect(parsed.data.material_type).toBe('个人陈述')
      expect(parsed.data.requirement?.obligation_nature).toBe('required')
      expect(parsed.data.current_version?.status).toBe('draft')
    }
  })

  it('解析带事实引用与建议的版本详情，并保留事实依据', () => {
    const version = {
      ...material.current_version,
      material_id: 'c0000000-0000-4000-8000-000000000001',
      base_version_id: null,
      fact_access_mode: 'standing',
      blocks: [
        {
          block_id: 'd0000000-0000-4000-8000-000000000001',
          title: '个人陈述',
          text: '现有文本',
          decision: 'pending',
          decided_at: null,
          suggestion: {
            base_text: '现有文本',
            candidate_text: '候选文本',
            reason: '补充科研经历',
            fact_refs: [factRef],
          },
          fact_refs: [factRef],
        },
      ],
      fact_refs: [factRef],
      authors: null,
      contributors: null,
      contribution_confirmed: false,
    }
    const parsed = versionDetailSchema.safeParse(version)
    expect(parsed.success).toBe(true)
    if (parsed.success) {
      expect(parsed.data.fact_refs).toHaveLength(1)
      expect(parsed.data.blocks[0].decision).toBe('pending')
      expect(parsed.data.blocks[0].fact_refs[0].fact_key).toBe('experience.research')
      expect(parsed.data.blocks[0].suggestion?.fact_refs[0].fact_key).toBe('experience.research')
    }
  })

  it('保留无建议区块的事实依据', () => {
    const block = {
      block_id: 'd0000000-0000-4000-8000-000000000001',
      title: null,
      text: '文本',
      decision: null,
      decided_at: null,
      suggestion: null,
      fact_refs: [factRef],
    }
    const parsed = materialBlockSchema.safeParse(block)
    expect(parsed.success).toBe(true)
    if (parsed.success) {
      expect(parsed.data.fact_refs).toHaveLength(1)
    }
  })

  it('拒绝非法区块决定', () => {
    const block = {
      block_id: 'd0000000-0000-4000-8000-000000000001',
      title: null,
      text: '文本',
      decision: 'unknown',
      decided_at: null,
      suggestion: null,
      fact_refs: [],
    }
    expect(materialBlockSchema.safeParse(block).success).toBe(false)
  })

  it('拒绝缺少必填字段的材料（保留有效 material_id）', () => {
    const withoutType = { ...material, material_type: undefined }
    expect(materialSchema.safeParse(withoutType).success).toBe(false)
    expect(materialSchema.safeParse(material).success).toBe(true)
  })
})
