import { z } from 'zod'

const categories = z.array(z.string().min(1)).min(1)
export const factAccessDisclosure = z.object({
  provider: z.string().min(1),
  model: z.string().nullable(),
  purposes: categories,
  fact_categories: categories,
  consent_scope: z.string().min(1),
  data_handling: z.string().min(1),
  scope_version: z.string().min(1),
})
export const factAccessConsent = z.object({
  consent_id: z.uuid(),
  fact_categories: categories,
  scope_version: z.string().min(1),
  status: z.enum(['active', 'revoked']),
  version_no: z.number().int().positive(),
  created_at: z.string(),
  revoked_at: z.string().nullable(),
})
export const factAccessState = z
  .object({
    enabled: z.boolean(),
    disclosure: factAccessDisclosure,
    consent: factAccessConsent.nullable(),
  })
  .refine(
    ({ enabled, consent, disclosure }) =>
      enabled ? consent !== null && consentMatches(consent, disclosure) : consent === null,
    { message: '开关状态与常驻授权不一致', path: ['consent'] },
  )
export const factAccessToggleResponse = factAccessState.and(
  z.object({
    changed: z.boolean(),
    revoked_grants: z.number().int().nonnegative().optional(),
  }),
)
export const factAccessGrant = z.object({
  grant_id: z.uuid(),
  operation_type: z.enum(['agent_run', 'material_draft']),
  operation_ref: z.uuid(),
  fact_categories: categories,
  fact_scope: z.record(z.string(), z.unknown()),
  scope_version: z.string().min(1),
  status: z.enum(['active', 'used', 'expired', 'revoked']),
  expires_at: z.string(),
  bound_operation_id: z.string().nullable(),
  created_at: z.string(),
  used_at: z.string().nullable(),
})
export const factAccessGrantResponse = z.object({ grant: factAccessGrant })
export const factAccessGrantCancelResponse = z.object({
  grant: factAccessGrant,
  revoked: z.boolean(),
})
export type FactAccessConsent = z.infer<typeof factAccessConsent>
export type FactAccessDisclosure = z.infer<typeof factAccessDisclosure>
export type FactAccessState = z.infer<typeof factAccessState>
export type FactAccessGrant = z.infer<typeof factAccessGrant>

function sameSet(a: string[], b: string[]) {
  return (
    a.length === b.length &&
    new Set(a).size === a.length &&
    new Set(b).size === b.length &&
    a.every((value) => b.includes(value))
  )
}

export function sameDisclosure(a: FactAccessDisclosure, b: FactAccessDisclosure) {
  return (
    a.provider === b.provider &&
    a.model === b.model &&
    a.scope_version === b.scope_version &&
    a.data_handling === b.data_handling &&
    a.consent_scope === b.consent_scope &&
    sameSet(a.purposes, b.purposes) &&
    sameSet(a.fact_categories, b.fact_categories)
  )
}

export function consentMatches(consent: FactAccessConsent, disclosure: FactAccessDisclosure) {
  return (
    consent.status === 'active' &&
    consent.revoked_at === null &&
    consent.scope_version === disclosure.scope_version &&
    sameSet(consent.fact_categories, disclosure.fact_categories)
  )
}

export function factAccessScopeLabel(value: string) {
  const labels: Record<string, string> = {
    requirement_extraction: '提取通知要求',
    candidate_planning: '生成候选计划',
    material_drafting: '草拟申请材料',
    basic: '基本信息',
    academic: '学业表现',
    language: '语言测试',
    certificate: '证书',
    competition: '竞赛',
    experience: '个人经历',
    other: '其他事实',
  }
  return Object.hasOwn(labels, value) ? labels[value]! : value
}

export function factAccessModeLabel(value: string | undefined) {
  const labels: Record<string, string> = {
    none: '未读取个人事实',
    standing: '常驻授权',
    temporary: '本次临时授权',
  }
  return value ? (labels[value] ?? value) : labels.none!
}
