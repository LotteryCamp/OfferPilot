import axios from 'axios'
import { z } from 'zod'
import { http } from '../../shared/http'
import {
  adminPasswordResetSchema,
  adminSettingsPayloadSchema,
  adminUserListParamsSchema,
  adminUserListSchema,
  adminUserRoleUpdateSchema,
  adminUserSchema,
  adminUserStatusUpdateSchema,
  officialIndexSyncSchema,
  officialSiteRegistrySchema,
  siteInputSchema,
  sitePatchSchema,
  siteSchema,
} from './contracts'
import type {
  AdminSettingsInput,
  AdminSettingsPayload,
  AdminUser,
  AdminUserList,
  AdminUserListParams,
  AdminUserRoleUpdate,
  AdminUserStatusUpdate,
  OfficialSite,
  OfficialSiteInput,
  OfficialSitePatch,
  OfficialSiteRegistry,
} from './contracts'

export async function readOfficialSiteRegistry(signal: AbortSignal): Promise<OfficialSiteRegistry> {
  const response = await http.get<unknown>('/admin/source-sites', { signal })
  return officialSiteRegistrySchema.parse(response.data)
}

export async function syncOfficialIndex(signal: AbortSignal) {
  const response = await http.post<unknown>('/admin/source-sites/sync', undefined, { signal })
  return z
    .object({
      result: z.object({ status: z.string() }).passthrough(),
      sync: officialIndexSyncSchema,
    })
    .parse(response.data)
}

export async function createOfficialSite(input: OfficialSiteInput, signal: AbortSignal) {
  const response = await http.post<unknown>('/admin/source-sites', siteInputSchema.parse(input), {
    signal,
  })
  return z.object({ site: siteSchema }).parse(response.data).site
}

export async function updateOfficialSite(
  siteId: string,
  patch: OfficialSitePatch,
  signal: AbortSignal,
) {
  const response = await http.patch<unknown>(
    `/admin/source-sites/${encodeURIComponent(siteId)}`,
    sitePatchSchema.parse(patch),
    { signal },
  )
  return z.object({ site: siteSchema }).parse(response.data).site
}

export async function deleteOfficialSite(siteId: string, signal: AbortSignal) {
  await http.delete(`/admin/source-sites/${encodeURIComponent(siteId)}`, { signal })
}

export async function readAdminSettings(signal: AbortSignal) {
  const response = await http.get<unknown>('/admin/settings', { signal })
  return adminSettingsPayloadSchema.parse(response.data)
}

export async function updateAdminSettings(input: AdminSettingsInput, signal: AbortSignal) {
  const response = await http.patch<unknown>('/admin/settings', input, { signal })
  return adminSettingsPayloadSchema.parse(response.data)
}

export async function readAdminUsers(
  params: AdminUserListParams,
  signal: AbortSignal,
): Promise<AdminUserList> {
  const response = await http.get<unknown>('/admin/users', {
    params: adminUserListParamsSchema.parse(params),
    signal,
  })
  return adminUserListSchema.parse(response.data)
}

export async function updateAdminUserStatus(
  userId: string,
  status: AdminUserStatusUpdate['status'],
  signal: AbortSignal,
): Promise<AdminUser> {
  const response = await http.patch<unknown>(
    `/admin/users/${encodeURIComponent(userId)}/status`,
    adminUserStatusUpdateSchema.parse({ status }),
    { signal },
  )
  return z.object({ user: adminUserSchema }).parse(response.data).user
}

export async function updateAdminUserRole(
  userId: string,
  accountType: AdminUserRoleUpdate['account_type'],
  signal: AbortSignal,
): Promise<AdminUser> {
  const response = await http.patch<unknown>(
    `/admin/users/${encodeURIComponent(userId)}/role`,
    adminUserRoleUpdateSchema.parse({ account_type: accountType }),
    { signal },
  )
  return z.object({ user: adminUserSchema }).parse(response.data).user
}

export async function resetAdminUserPassword(
  userId: string,
  newPassword: string,
  signal: AbortSignal,
): Promise<AdminUser> {
  const response = await http.post<unknown>(
    `/admin/users/${encodeURIComponent(userId)}/password-reset`,
    adminPasswordResetSchema.parse({ new_password: newPassword }),
    { signal },
  )
  return z.object({ user: adminUserSchema }).parse(response.data).user
}

export function adminError(
  cause: unknown,
  forbiddenMessage = '当前账户不是管理员，无法管理来源配置。',
): string {
  if (cause instanceof z.ZodError) {
    const issue = cause.issues[0]
    if (issue?.message) return issue.message
    return '返回的数据格式不符合管理接口约定，请刷新后重试。'
  }
  if (axios.isAxiosError(cause)) {
    const status = cause.response?.status
    const code = cause.response?.data?.error?.code
    const messages: Record<string, string> = {
      config_file_not_configured: '未启用运行配置文件，配置修改不可用。',
      config_write_failed: '配置文件写盘失败，请检查目录权限后重试。',
      source_site_not_found: '未找到该官方站点，请刷新列表后重试。',
      official_site_managed_centrally: '中心索引站点只能修改启停与备注，请刷新后重试。',
      official_site_removed_centrally: '该站点已从中心索引移除，无法启用。',
      official_index_not_configured: '尚未配置中心索引地址，无法同步。',
      official_index_unavailable: '暂时无法访问中心索引，请稍后重试。',
      official_index_invalid: '中心索引数据未通过校验，请检查发布内容。',
      official_index_conflict: '中心索引与本地站点存在域名冲突，请核对后重试。',
      user_not_found: '未找到该账户，请刷新用户列表后重试。',
      account_deleted: '该账户已删除，无法继续操作。',
      self_administration_forbidden: '不能在用户管理中修改自己的账户。',
      last_admin_required: '系统必须保留至少一个有效管理员。',
    }
    if (typeof code === 'string' && messages[code]) return messages[code]!
    const parsed = z
      .object({ error: z.object({ message: z.string(), next: z.string().optional() }) })
      .safeParse(cause.response?.data)
    if (parsed.success && status !== undefined && status < 500)
      return [parsed.data.error.message, parsed.data.error.next].filter(Boolean).join('；')
    if (status === 403) return forbiddenMessage
    if (status === undefined) return '暂时无法连接管理服务，请检查网络后重试。'
    return '管理操作暂无法确认，请刷新后核对。'
  }
  return cause instanceof Error ? cause.message : '管理操作暂无法确认。'
}

export type {
  AdminSettingsPayload,
  OfficialSite,
  OfficialSiteInput,
  OfficialSitePatch,
  OfficialSiteRegistry,
}
