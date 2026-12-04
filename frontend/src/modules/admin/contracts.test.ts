import { describe, expect, it } from 'vitest'
import {
  adminPasswordResetSchema,
  adminSettingsPayloadSchema,
  adminUserListParamsSchema,
  adminUserListSchema,
  adminUserRoleUpdateSchema,
  adminUserStatusUpdateSchema,
  officialSiteRegistrySchema,
  siteInputSchema,
  sitePatchSchema,
  siteSchema,
} from './contracts'

describe('官方站点契约', () => {
  it('标准化域名、名称与入口', () => {
    const site = siteInputSchema.parse({
      school: ' 福州大学 ',
      domain: ' .Example.EDU.cn ',
      enabled: true,
      notes: '  研究生院通知  ',
      entries: [
        {
          url: 'https://yjsy.example.edu.cn/tzgg',
          label: ' 通知公告 ',
          enabled: true,
          purpose: 'recommendation',
        },
      ],
    })
    expect(site.school).toBe('福州大学')
    expect(site.domain).toBe('example.edu.cn')
    expect(site.notes).toBe('研究生院通知')
    expect(site.entries[0]?.label).toBe('通知公告')
    expect(site.entries[0]?.purpose).toBe('recommendation')
    expect(
      siteInputSchema.parse({
        school: '福州大学',
        domain: 'example.edu.cn',
        enabled: true,
        notes: null,
        entries: [{ url: 'https://example.edu.cn/a', label: null, enabled: true }],
      }).entries[0]?.purpose,
    ).toBe('both')
  })

  it('拒绝带协议、路径或非法字符的域名', () => {
    for (const domain of ['https://example.edu.cn', 'example.edu.cn/tzgg', 'exa mple.edu.cn'])
      expect(
        siteInputSchema.safeParse({
          school: '福州大学',
          domain,
          enabled: true,
          notes: null,
          entries: [],
        }).success,
      ).toBe(false)
  })

  it('拒绝带账号信息或非 HTTP(S) 的入口链接', () => {
    for (const url of [
      'javascript:alert(1)',
      'https://user:pass@example.edu.cn/notice',
      'ftp://example.edu.cn/notice',
    ])
      expect(
        siteInputSchema.safeParse({
          school: '福州大学',
          domain: 'example.edu.cn',
          enabled: true,
          notes: null,
          entries: [{ url, label: null, enabled: true }],
        }).success,
      ).toBe(false)
  })

  it('解析站点列表响应并允许仅修改启用状态', () => {
    const site = siteSchema.parse({
      id: 'b0000000-0000-4000-8000-000000000001',
      school: '福州大学',
      domain: 'example.edu.cn',
      enabled: true,
      notes: null,
      central_id: 'fzu',
      aliases: ['福大'],
      source: 'central',
      central_missing: false,
      created_at: '2026-12-04T10:00:00+08:00',
      updated_at: '2026-12-04T10:00:00+08:00',
      entries: [
        {
          id: 'c0000000-0000-4000-8000-000000000001',
          url: 'https://example.edu.cn/tzgg',
          label: null,
          enabled: true,
          purpose: 'both',
        },
      ],
    })
    expect(site.entries).toHaveLength(1)
    expect(site.source).toBe('central')
    expect(site.aliases).toEqual(['福大'])
    expect(sitePatchSchema.parse({ enabled: false })).toEqual({ enabled: false })
  })

  it('读取中心索引同步状态', () => {
    const registry = officialSiteRegistrySchema.parse({
      sites: [],
      sync: {
        configured: true,
        source_url: 'https://index.example.com/official-index.json',
        revision: 12,
        synced_at: '2026-12-04T10:00:00+08:00',
        attempted_at: '2026-12-04T10:00:00+08:00',
        site_count: 18,
        error: null,
      },
    })
    expect(registry.sync.revision).toBe(12)
    expect(registry.sync.error).toBeNull()
  })
})

describe('运行配置契约', () => {
  it('读取模型、搜索、爬虫与巡检设置及密钥配置状态', () => {
    const payload = adminSettingsPayloadSchema.parse({
      config_file: '/srv/offerpilot/runtime.yaml',
      writable: true,
      settings: {
        timezone: 'Asia/Shanghai',
        model: {
          provider: 'OpenAI 兼容模型服务',
          name: 'gpt-4.1-mini',
          api_url: 'https://api.example.com/v1',
          api_key_configured: true,
          timeout_seconds: 180,
        },
        source_discovery: {
          search_provider: 'serper',
          bocha_api_key_configured: false,
          serper_api_key_configured: true,
          search_api_url: '',
          search_timeout_seconds: 15,
          search_max_results: 10,
          crawler_enabled: true,
          crawler_max_pages: 3,
          crawler_per_host_delay_seconds: 1,
          crawler_max_candidates_per_site: 20,
          patrol_tick_seconds: 300,
          patrol_refresh_interval_seconds: 86400,
          patrol_discovery_interval_seconds: 86400,
          patrol_batch_size: 20,
        },
      },
    })
    expect(payload.settings.timezone).toBe('Asia/Shanghai')
    expect(payload.settings.model.api_key_configured).toBe(true)
    expect(payload.settings.source_discovery.serper_api_key_configured).toBe(true)
    expect(payload.settings.source_discovery.bocha_api_key_configured).toBe(false)
  })

  it('缺少运行配置分组时停止展示', () => {
    expect(
      adminSettingsPayloadSchema.safeParse({
        config_file: null,
        writable: false,
        settings: {},
      }).success,
    ).toBe(false)
  })
})

describe('管理员用户契约', () => {
  const user = {
    id: '00000000-0000-4000-8000-000000000101',
    email: 'user@example.com',
    display_name: '示例用户',
    account_type: 'applicant',
    status: 'active',
    workspace_id: '00000000-0000-4000-8000-000000000102',
    created_at: '2026-11-23T08:00:00+00:00',
    updated_at: '2026-11-24T08:00:00+00:00',
    deleted_at: null,
  }

  it('读取账户列表与分页信息', () => {
    const list = adminUserListSchema.parse({
      users: [user, { ...user, id: '00000000-0000-4000-8000-000000000103', account_type: 'admin' }],
      total: 2,
      limit: 20,
      offset: 0,
    })
    expect(list.users).toHaveLength(2)
    expect(list.users[1]?.account_type).toBe('admin')
    expect(list.total).toBe(2)
  })

  it('拒绝未知的状态与账户类型', () => {
    for (const patch of [{ status: 'pending' }, { status: 'unknown' }])
      expect(adminUserStatusUpdateSchema.safeParse(patch).success).toBe(false)
    expect(adminUserRoleUpdateSchema.safeParse({ account_type: 'admin' }).success).toBe(true)
    expect(adminUserRoleUpdateSchema.safeParse({ account_type: 'owner' }).success).toBe(false)
    expect(
      adminUserListSchema.safeParse({
        users: [{ ...user, status: 'deleted' }],
        total: 1,
        limit: 20,
        offset: 0,
      }).success,
    ).toBe(false)
  })

  it('标准化搜索条件并限制分页大小', () => {
    const params = adminUserListParamsSchema.parse({
      search: '  张三  ',
      status: 'disabled',
      account_type: 'applicant',
      limit: 50,
      offset: 100,
    })
    expect(params.search).toBe('张三')
    expect(params.status).toBe('disabled')
    expect(params.account_type).toBe('applicant')
    expect(adminUserListParamsSchema.safeParse({ search: 'x'.repeat(161) }).success).toBe(false)
    expect(adminUserListParamsSchema.safeParse({ limit: 101 }).success).toBe(false)
    expect(adminUserListParamsSchema.safeParse({ offset: -1 }).success).toBe(false)
  })

  it('校验重置密码长度', () => {
    expect(adminPasswordResetSchema.safeParse({ new_password: 'short' }).success).toBe(false)
    expect(adminPasswordResetSchema.safeParse({ new_password: 'x'.repeat(129) }).success).toBe(
      false,
    )
    expect(adminPasswordResetSchema.safeParse({ new_password: 'long-enough' }).success).toBe(true)
  })
})
