import { z } from 'zod'

const SITE_DOMAIN_RE = /^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$/

function normalizeDomain(value: string) {
  return value.trim().toLowerCase().replace(/^\./, '')
}

export const publicHttpUrlSchema = z.url().refine((value) => {
  try {
    const url = new URL(value)
    return (
      ['http:', 'https:'].includes(url.protocol) &&
      !url.username &&
      !url.password &&
      value.length <= 500
    )
  } catch {
    return false
  }
}, '请填写不含账号信息的 HTTP(S) 链接')

export const entryPurposeSchema = z.enum(['recommendation', 'admission', 'both'])
export type EntryPurpose = z.infer<typeof entryPurposeSchema>

export const siteEntrySchema = z.object({
  id: z.uuid(),
  url: z.string(),
  label: z.string().nullable(),
  enabled: z.boolean(),
  purpose: entryPurposeSchema,
})
export type OfficialSiteEntry = z.infer<typeof siteEntrySchema>

export const siteSchema = z.object({
  id: z.uuid(),
  school: z.string(),
  domain: z.string(),
  enabled: z.boolean(),
  notes: z.string().nullable(),
  central_id: z.string().nullable(),
  aliases: z.array(z.string()),
  source: z.enum(['central', 'local']),
  central_missing: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
  entries: z.array(siteEntrySchema),
})
export type OfficialSite = z.infer<typeof siteSchema>

export const siteEntryInputSchema = z.object({
  url: publicHttpUrlSchema,
  label: z.string().trim().max(120, '入口名称最多 120 字').nullable(),
  enabled: z.boolean(),
  purpose: entryPurposeSchema.default('both'),
})
export type OfficialSiteEntryInput = z.infer<typeof siteEntryInputSchema>

export const siteDomainSchema = z
  .string()
  .trim()
  .min(3, '请填写站点域名')
  .max(255, '域名最多 255 个字符')
  .refine(
    (value) => SITE_DOMAIN_RE.test(normalizeDomain(value)),
    '请填写不带协议的域名，例如 example.edu.cn',
  )
  .transform(normalizeDomain)

export const siteInputSchema = z.object({
  school: z.string().trim().min(1, '请填写学校名称').max(120, '学校名称最多 120 字'),
  domain: siteDomainSchema,
  enabled: z.boolean(),
  notes: z.string().trim().max(2000, '备注最多 2000 字').nullable(),
  entries: z.array(siteEntryInputSchema).max(20, '每个站点最多 20 个入口'),
})
export type OfficialSiteInput = z.infer<typeof siteInputSchema>

export const sitePatchSchema = siteInputSchema.partial()
export type OfficialSitePatch = z.infer<typeof sitePatchSchema>

export const officialIndexSyncSchema = z.object({
  configured: z.boolean(),
  source_url: z.string().nullable(),
  revision: z.number().int().positive().nullable(),
  synced_at: z.string().nullable(),
  attempted_at: z.string().nullable(),
  site_count: z.number().int().nonnegative(),
  error: z
    .object({
      code: z.string(),
      message: z.string(),
      at: z.string().optional(),
    })
    .nullable(),
})
export type OfficialIndexSync = z.infer<typeof officialIndexSyncSchema>

export const officialSiteRegistrySchema = z.object({
  sites: z.array(siteSchema),
  sync: officialIndexSyncSchema,
})
export type OfficialSiteRegistry = z.infer<typeof officialSiteRegistrySchema>

export const sourceDiscoverySettingsSchema = z.object({
  search_provider: z.string(),
  bocha_api_key_configured: z.boolean(),
  serper_api_key_configured: z.boolean(),
  search_api_url: z.string(),
  search_timeout_seconds: z.number(),
  search_max_results: z.number().int(),
  crawler_enabled: z.boolean(),
  crawler_max_pages: z.number().int(),
  crawler_per_host_delay_seconds: z.number(),
  crawler_max_candidates_per_site: z.number().int(),
  patrol_tick_seconds: z.number().int(),
  patrol_refresh_interval_seconds: z.number().int(),
  patrol_discovery_interval_seconds: z.number().int(),
  patrol_batch_size: z.number().int(),
})
export type SourceDiscoverySettings = z.infer<typeof sourceDiscoverySettingsSchema>

export const modelSettingsSchema = z.object({
  provider: z.string(),
  name: z.string(),
  api_url: z.string(),
  api_key_configured: z.boolean(),
  timeout_seconds: z.number(),
})
export const adminSettingsPayloadSchema = z.object({
  config_file: z.string().nullable(),
  writable: z.boolean(),
  settings: z
    .object({
      model: modelSettingsSchema,
      source_discovery: sourceDiscoverySettingsSchema,
    })
    .passthrough(),
})
export type AdminSettingsPayload = z.infer<typeof adminSettingsPayloadSchema>

export interface ModelSettingsInput {
  provider?: string
  name?: string
  api_url?: string
  api_key?: string
  timeout_seconds?: number
}

export interface SourceDiscoverySettingsInput {
  search_provider: 'bocha' | 'serper'
  bocha_api_key?: string
  serper_api_key?: string
  search_api_url?: string
  search_timeout_seconds?: number
  search_max_results?: number
  crawler_enabled?: boolean
  crawler_max_pages?: number
  crawler_per_host_delay_seconds?: number
  crawler_max_candidates_per_site?: number
  patrol_tick_seconds?: number
  patrol_refresh_interval_seconds?: number
  patrol_discovery_interval_seconds?: number
  patrol_batch_size?: number
}

export interface AdminSettingsInput {
  model?: ModelSettingsInput
  source_discovery?: SourceDiscoverySettingsInput
}

export const adminUserStatusSchema = z.enum(['pending', 'active', 'disabled'])
export type AdminUserStatus = z.infer<typeof adminUserStatusSchema>

export const adminAccountTypeSchema = z.enum(['applicant', 'admin'])
export type AdminAccountType = z.infer<typeof adminAccountTypeSchema>

export const adminUserSchema = z.object({
  id: z.uuid(),
  email: z.string(),
  display_name: z.string(),
  account_type: adminAccountTypeSchema,
  status: adminUserStatusSchema,
  workspace_id: z.uuid(),
  created_at: z.string(),
  updated_at: z.string(),
  deleted_at: z.string().nullable(),
})
export type AdminUser = z.infer<typeof adminUserSchema>

export const adminUserListSchema = z.object({
  users: z.array(adminUserSchema),
  total: z.number().int().nonnegative(),
  limit: z.number().int().positive(),
  offset: z.number().int().nonnegative(),
})
export type AdminUserList = z.infer<typeof adminUserListSchema>

export const adminUserListParamsSchema = z.object({
  search: z.string().trim().max(160, '搜索内容最多 160 字').optional(),
  status: adminUserStatusSchema.optional(),
  account_type: adminAccountTypeSchema.optional(),
  limit: z.number().int().min(1).max(100).optional(),
  offset: z.number().int().nonnegative().optional(),
})
export type AdminUserListParams = z.infer<typeof adminUserListParamsSchema>

export const adminUserStatusUpdateSchema = z.object({
  status: z.enum(['active', 'disabled']),
})
export type AdminUserStatusUpdate = z.infer<typeof adminUserStatusUpdateSchema>

export const adminUserRoleUpdateSchema = z.object({
  account_type: adminAccountTypeSchema,
})
export type AdminUserRoleUpdate = z.infer<typeof adminUserRoleUpdateSchema>

export const adminPasswordResetSchema = z.object({
  new_password: z.string().min(8, '新密码至少 8 个字符').max(128, '新密码最多 128 个字符'),
})
export type AdminPasswordReset = z.infer<typeof adminPasswordResetSchema>
