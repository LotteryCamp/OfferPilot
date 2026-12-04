<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElAlert, ElButton, ElInput, ElSwitch } from 'element-plus'
import { safeSourceUrl } from '../sources/presentation'
import StatePanel from '../../shared/ui/StatePanel.vue'
import {
  adminError,
  createOfficialSite,
  deleteOfficialSite,
  readOfficialSites,
  updateOfficialSite,
} from './api'
import { siteInputSchema } from './contracts'
import type { OfficialSite } from './contracts'

interface EntryDraft {
  url: string
  label: string
  enabled: boolean
}

interface SiteDraft {
  school: string
  domain: string
  enabled: boolean
  notes: string
  entries: EntryDraft[]
}

const sites = ref<OfficialSite[]>([])
const loading = ref(false)
const saving = ref(false)
const deleting = ref<string | null>(null)
const toggling = ref<string | null>(null)
const error = ref('')
const notice = ref('')
const formError = ref('')
const editorOpen = ref(false)
const editingId = ref<string | null>(null)
const draft = reactive<SiteDraft>({
  school: '',
  domain: '',
  enabled: true,
  notes: '',
  entries: [],
})
const entryDrafts = computed<EntryDraft[]>(() => draft.entries)

let controller: AbortController | undefined

async function load() {
  controller?.abort()
  const request = new AbortController()
  controller = request
  loading.value = true
  error.value = ''
  try {
    sites.value = await readOfficialSites(request.signal)
  } catch (cause) {
    if (!request.signal.aborted) error.value = adminError(cause)
  } finally {
    if (controller === request) loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  Object.assign(draft, {
    school: '',
    domain: '',
    enabled: true,
    notes: '',
    entries: [] as EntryDraft[],
  })
  formError.value = ''
  notice.value = ''
  editorOpen.value = true
}

function openEdit(site: OfficialSite) {
  editingId.value = site.id
  Object.assign(draft, {
    school: site.school,
    domain: site.domain,
    enabled: site.enabled,
    notes: site.notes ?? '',
    entries: site.entries.map((entry) => ({
      url: entry.url,
      label: entry.label ?? '',
      enabled: entry.enabled,
    })),
  })
  formError.value = ''
  notice.value = ''
  editorOpen.value = true
}

function closeEditor() {
  editorOpen.value = false
  editingId.value = null
  formError.value = ''
}

function addEntry() {
  if (draft.entries.length < 20) draft.entries.push({ url: '', label: '', enabled: true })
}

function removeEntry(entry: EntryDraft) {
  const index = draft.entries.indexOf(entry)
  if (index >= 0) draft.entries.splice(index, 1)
}

async function save() {
  formError.value = ''
  const parsed = siteInputSchema.safeParse({
    school: draft.school,
    domain: draft.domain,
    enabled: draft.enabled,
    notes: draft.notes.trim() ? draft.notes : null,
    entries: draft.entries
      .filter((entry) => entry.url.trim() || entry.label.trim())
      .map((entry) => ({
        url: entry.url.trim(),
        label: entry.label.trim() || null,
        enabled: entry.enabled,
      })),
  })
  if (!parsed.success) {
    formError.value = parsed.error.issues[0]?.message ?? '请核对站点信息。'
    return
  }
  saving.value = true
  const request = new AbortController()
  try {
    if (editingId.value) await updateOfficialSite(editingId.value, parsed.data, request.signal)
    else await createOfficialSite(parsed.data, request.signal)
    notice.value = editingId.value ? '站点已更新。' : '站点已新增。'
    closeEditor()
    await load()
  } catch (cause) {
    formError.value = adminError(cause)
  } finally {
    saving.value = false
  }
}

async function toggleSite(site: OfficialSite, value: string | number | boolean) {
  const enabled = value === true
  toggling.value = site.id
  error.value = ''
  try {
    const updated = await updateOfficialSite(site.id, { enabled }, new AbortController().signal)
    sites.value = sites.value.map((item) => (item.id === updated.id ? updated : item))
    notice.value = enabled ? `已启用 ${site.school}。` : `已停用 ${site.school}。`
  } catch (cause) {
    error.value = adminError(cause)
    await load()
  } finally {
    toggling.value = null
  }
}

async function removeSite(site: OfficialSite) {
  if (!window.confirm(`删除站点“${site.school}（${site.domain}）”及其全部入口？`)) return
  deleting.value = site.id
  error.value = ''
  try {
    await deleteOfficialSite(site.id, new AbortController().signal)
    notice.value = '站点已删除。'
    await load()
  } catch (cause) {
    error.value = adminError(cause)
  } finally {
    deleting.value = null
  }
}

onMounted(load)
onUnmounted(() => controller?.abort())
</script>

<template>
  <section class="page admin-page business-module" data-testid="admin-sites">
    <div class="page-header admin-heading">
      <div>
        <p class="eyebrow">系统管理</p>
        <h1>官方站点</h1>
        <p class="muted">
          登记学校官方域名与常用入口，供爬虫和定时巡检发现公开通知。停用站点不会删除已有来源。
        </p>
      </div>
      <ElButton type="primary" data-testid="site-create" @click="openCreate">新增站点</ElButton>
    </div>

    <ElAlert type="info" :closable="false" class="admin-notice">
      站点清单仅管理员可读写。爬虫遵守 robots.txt 与按主机节流，只读取公开页面。
    </ElAlert>
    <p v-if="notice" role="status" class="admin-notice-text">{{ notice }}</p>
    <p v-if="error" role="alert" class="error-text" data-testid="admin-sites-error">{{ error }}</p>

    <section v-if="editorOpen" class="panel site-editor" data-testid="site-editor">
      <div class="section-heading">
        <h2>{{ editingId ? '编辑站点' : '新增站点' }}</h2>
        <ElButton :disabled="saving" @click="closeEditor">取消</ElButton>
      </div>
      <div class="site-fields">
        <label class="site-field" for="site-school">
          <span>学校名称</span>
          <ElInput id="site-school" v-model="draft.school" maxlength="120" />
        </label>
        <label class="site-field" for="site-domain">
          <span>站点域名</span>
          <ElInput id="site-domain" v-model="draft.domain" placeholder="example.edu.cn" />
        </label>
        <label class="site-field" for="site-notes">
          <span>备注</span>
          <ElInput id="site-notes" v-model="draft.notes" maxlength="2000" />
        </label>
        <label class="site-enabled">
          <ElSwitch v-model="draft.enabled" />
          <span>启用该站点</span>
        </label>
      </div>

      <div class="site-entries">
        <div class="site-entries-head">
          <h3>入口页面</h3>
          <ElButton :disabled="draft.entries.length >= 20" @click="addEntry">添加入口</ElButton>
        </div>
        <p v-if="!draft.entries.length" class="muted">
          未添加入口时，爬虫按域名从站点首页发现公开页面。
        </p>
        <div v-for="row in entryDrafts" :key="row.url + row.label" class="site-entry-row">
          <ElInput v-model="row.url" placeholder="填写公开通知链接，如 example.edu.cn/tzgg" />
          <ElInput v-model="row.label" placeholder="入口名称（可选）" maxlength="120" />
          <ElSwitch v-model="row.enabled" />
          <ElButton text @click="removeEntry(row)">移除</ElButton>
        </div>
      </div>

      <p v-if="formError" role="alert" class="error-text" data-testid="site-form-error">
        {{ formError }}
      </p>
      <div class="form-actions">
        <ElButton type="primary" :loading="saving" data-testid="site-save" @click="save"
          >保存站点</ElButton
        >
        <ElButton :disabled="saving" @click="closeEditor">取消</ElButton>
      </div>
    </section>

    <StatePanel
      v-if="loading && !sites.length"
      kind="loading"
      title="正在读取官方站点"
      description="请稍候，正在连接站点清单。"
    />
    <StatePanel
      v-else-if="error && !sites.length"
      kind="error"
      title="无法读取官方站点"
      :description="error"
      retry
      @retry="load"
    />
    <section v-else-if="!sites.length" class="panel site-empty">
      <p class="muted">尚未登记官方站点。新增后，爬虫与定时巡检会按清单查找公开通知。</p>
    </section>
    <div v-else class="site-list">
      <article
        v-for="site in sites"
        :key="site.id"
        class="card site-card"
        data-testid="site-card"
        :data-site-id="site.id"
        :data-enabled="site.enabled"
      >
        <header class="site-card-head">
          <div>
            <h2>{{ site.school }}</h2>
            <p class="muted">{{ site.domain }}</p>
          </div>
          <div class="site-actions">
            <label class="site-toggle">
              <ElSwitch
                :model-value="site.enabled"
                :loading="toggling === site.id"
                @change="toggleSite(site, $event)"
              />
              <span>{{ site.enabled ? '已启用' : '已停用' }}</span>
            </label>
            <ElButton @click="openEdit(site)">编辑</ElButton>
            <ElButton :loading="deleting === site.id" @click="removeSite(site)">删除</ElButton>
          </div>
        </header>
        <p v-if="site.notes" class="muted">{{ site.notes }}</p>
        <ul v-if="site.entries.length" class="site-entry-list">
          <li v-for="entry in site.entries" :key="entry.id" :data-enabled="entry.enabled">
            <span class="site-entry-label">{{ entry.label || '未命名入口' }}</span>
            <a
              v-if="safeSourceUrl(entry.url)"
              :href="safeSourceUrl(entry.url) ?? undefined"
              target="_blank"
              rel="noopener noreferrer"
              class="break-text"
              >{{ entry.url }}</a
            >
            <span v-else class="break-text">{{ entry.url }}</span>
            <span class="site-entry-state">{{ entry.enabled ? '已启用' : '已停用' }}</span>
          </li>
        </ul>
        <p v-else class="muted">未登记入口，爬虫按域名从站点首页发现页面。</p>
      </article>
    </div>
  </section>
</template>

<style scoped>
.admin-page {
  display: grid;
  gap: var(--space-3);
}

.admin-heading {
  align-items: flex-start;
  margin-bottom: 0;
}

.admin-heading p {
  max-width: 72ch;
  margin-top: var(--space-1);
}

.admin-notice {
  margin-bottom: var(--space-2);
}

.admin-notice-text {
  color: var(--detail-ink);
  font-size: var(--text-small);
}

.site-editor {
  display: grid;
  gap: var(--space-4);
  margin-top: var(--space-2);
}

.site-editor h2 {
  margin: 0;
}

.site-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3) var(--space-4);
}

.site-field {
  display: grid;
  gap: var(--space-1);
  min-width: 0;
}

.site-field > span {
  font-size: var(--text-label);
  font-weight: 600;
}

.site-enabled,
.site-toggle {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-label);
}

.site-enabled {
  align-self: end;
  min-height: 40px;
}

.site-entries {
  display: grid;
  gap: var(--space-2);
  padding-top: var(--space-3);
  border-top: 1px solid var(--page2-line);
}

.site-entries-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.site-entries-head h3 {
  margin: 0;
}

.site-entry-row {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 1fr) auto auto;
  align-items: center;
  gap: var(--space-2);
}

.site-list {
  display: grid;
  gap: var(--space-3);
}

.site-card {
  display: grid;
  gap: var(--space-2);
}

.site-card-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2) var(--space-4);
}

.site-card h2 {
  margin: 0;
  font-size: 1.125rem;
}

.site-card-head p {
  margin: var(--space-1) 0 0;
  font-family: var(--font-mono);
  font-size: var(--text-small);
}

.site-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}

.site-entry-list {
  display: grid;
  gap: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}

.site-entry-list li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 2fr) auto;
  align-items: baseline;
  gap: var(--space-2) var(--space-4);
  padding-block: var(--space-2);
  border-top: 1px solid var(--page2-line);
  font-size: var(--text-small);
}

.site-entry-label {
  font-weight: 600;
}

.site-entry-state {
  color: var(--page2-muted);
  white-space: nowrap;
}

.site-entry-list li[data-enabled='false'] {
  opacity: 0.62;
}

@media (max-width: 760px) {
  .site-fields,
  .site-entry-row,
  .site-entry-list li {
    grid-template-columns: minmax(0, 1fr);
  }

  .site-entry-row {
    padding-block: var(--space-2);
    border-top: 1px dashed var(--page2-line);
  }
}
</style>
