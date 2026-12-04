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

export const siteEntrySchema = z.object({
  id: z.uuid(),
  url: z.string(),
  label: z.string().nullable(),
  enabled: z.boolean(),
})
export type OfficialSiteEntry = z.infer<typeof siteEntrySchema>

export const siteSchema = z.object({
  id: z.uuid(),
  school: z.string(),
  domain: z.string(),
  enabled: z.boolean(),
  notes: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  entries: z.array(siteEntrySchema),
})
export type OfficialSite = z.infer<typeof siteSchema>

export const siteEntryInputSchema = z.object({
  url: publicHttpUrlSchema,
  label: z.string().trim().max(120, '入口名称最多 120 字').nullable(),
  enabled: z.boolean(),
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

export const adminSettingsPayloadSchema = z.object({
  config_file: z.string().nullable(),
  writable: z.boolean(),
  settings: z
    .object({
      source_discovery: sourceDiscoverySettingsSchema,
    })
    .passthrough(),
})
export type AdminSettingsPayload = z.infer<typeof adminSettingsPayloadSchema>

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
