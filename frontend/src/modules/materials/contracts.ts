import { z } from 'zod'

const uuid = z.uuid()

export const materialRequirementSchema = z.object({
  requirement_id: uuid,
  label: z.string(),
  obligation_nature: z.enum(['required', 'advised', 'optional', 'to_verify']),
})

export const factRefSchema = z.object({
  fact_id: uuid,
  fact_key: z.string(),
  version_no: z.number().int(),
  value_hash: z.string(),
})

export const blockSuggestionSchema = z.object({
  base_text: z.string(),
  candidate_text: z.string(),
  reason: z.string(),
  fact_refs: z.array(factRefSchema),
})

export const materialBlockSchema = z.object({
  block_id: uuid,
  title: z.string().nullable(),
  text: z.string(),
  decision: z.enum(['pending', 'accepted', 'rejected', 'edited']).nullable(),
  decided_at: z.string().nullable(),
  suggestion: blockSuggestionSchema.nullable(),
  fact_refs: z.array(factRefSchema),
})

export const versionSummarySchema = z.object({
  version_id: uuid,
  version_no: z.number().int(),
  status: z.enum(['draft', 'final', 'frozen']),
  is_current: z.boolean(),
  block_count: z.number().int(),
  pending_block_count: z.number().int(),
  missing_fact_keys: z.array(z.string()),
  stale_facts: z.array(z.unknown()),
  created_at: z.string(),
  finalized_at: z.string().nullable(),
})

export const materialSchema = z.object({
  material_id: uuid,
  matter_id: uuid,
  material_type: z.string(),
  requirement: materialRequirementSchema.nullable(),
  current_version: versionSummarySchema.nullable(),
  latest_final_version: versionSummarySchema.nullable(),
  versions: z.array(versionSummarySchema),
  created_at: z.string(),
})

export const versionDetailSchema = versionSummarySchema.extend({
  material_id: uuid,
  base_version_id: uuid.nullable(),
  fact_access_mode: z.enum(['standing', 'temporary', 'none']),
  blocks: z.array(materialBlockSchema),
  fact_refs: z.array(factRefSchema),
  authors: z.string().nullable(),
  contributors: z.string().nullable(),
  contribution_confirmed: z.boolean(),
})

export const materialExportSchema = z.object({
  export_id: uuid,
  version_id: uuid,
  material_id: uuid,
  version_no: z.number().int(),
  is_draft: z.boolean(),
  filename: z.string(),
  content_hash: z.string(),
  byte_size: z.number().int(),
  created_at: z.string(),
  download_path: z.string(),
})

export type Material = z.infer<typeof materialSchema>
export type MaterialVersion = z.infer<typeof versionSummarySchema>
export type MaterialVersionDetail = z.infer<typeof versionDetailSchema>
export type MaterialBlock = z.infer<typeof materialBlockSchema>
export type MaterialExport = z.infer<typeof materialExportSchema>

export interface CreateMaterialInput {
  material_type: string
  requirement_id?: string
}

export interface DraftVersionInput {
  base_version_id?: string
  block_ids?: string[]
  instruction?: string
  fact_ids: string[]
  fact_access_grant_id?: string
  expected_fact_access_mode?: 'none' | 'standing' | 'temporary'
}

export interface ManualVersionInput {
  blocks: Array<{ title?: string; text: string }>
}

export type UpdateBlockInput = { text: string } | { decision: 'accepted' | 'rejected' | 'pending' }

export interface FinalizeInput {
  authors?: string
  contributors?: string
  contribution_confirmed: true
}
