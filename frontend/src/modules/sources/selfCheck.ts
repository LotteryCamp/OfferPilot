import { z } from 'zod'

export const selfCheckGapSchema = z.object({
  gap_type: z.string().min(1),
  description: z.string().min(1),
  locator: z.string().nullable(),
  source_id: z.uuid().nullable(),
  snapshot_id: z.uuid().nullable(),
})

export const selfCheckSchema = z.object({
  conclusion: z.string().min(1),
  reason: z.string().min(1),
  missing_fields: z.array(z.string()),
  missing_names: z.record(z.string(), z.string()).optional(),
  computed_deadline_at: z.string().nullable(),
  gaps: z.array(selfCheckGapSchema),
})

export const optionalSelfCheckSchema = selfCheckSchema.nullable().optional()

const conclusions: Record<string, string> = {
  matched: '按现有信息符合',
  not_matched: '按现有信息不符合',
  missing_info: '待补充信息',
  needs_user_review: '待用户核对',
}

export function selfCheckLabel(value: string) {
  return Object.hasOwn(conclusions, value) ? conclusions[value]! : '待核对'
}

export function missingNames(
  check: Pick<z.infer<typeof selfCheckSchema>, 'missing_fields' | 'missing_names'>,
) {
  return [
    ...new Set(
      check.missing_fields.map(
        (field) =>
          check.missing_names?.[field] ??
          (/^[a-z][a-z0-9_.]*$/.test(field) ? '本条要求中的相关信息' : field),
      ),
    ),
  ].join('、')
}

export function selfCheckTone(value: string): 'success' | 'danger' | 'warning' | 'info' {
  if (value === 'matched') return 'success'
  if (value === 'not_matched') return 'danger'
  if (value === 'missing_info' || value === 'needs_user_review') return 'warning'
  return 'info'
}
