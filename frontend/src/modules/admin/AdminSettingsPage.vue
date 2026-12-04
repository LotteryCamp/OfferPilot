<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElAlert, ElButton, ElInput, ElSwitch } from 'element-plus'
import StatePanel from '../../shared/ui/StatePanel.vue'
import { adminError, readAdminSettings, updateAdminSettings } from './api'
import type {
  AdminSettingsInput,
  AdminSettingsPayload,
  ModelSettingsInput,
  SourceDiscoverySettingsInput,
} from './contracts'

const props = defineProps<{
  section: 'model' | 'source'
}>()

interface SettingsDraft {
  model_provider: string
  model_name: string
  model_api_url: string
  model_timeout_seconds: number
  search_provider: 'bocha' | 'serper'
  search_api_url: string
  search_timeout_seconds: number
  search_max_results: number
  crawler_enabled: boolean
  crawler_max_pages: number
  crawler_per_host_delay_seconds: number
  crawler_max_candidates_per_site: number
  patrol_tick_seconds: number
  patrol_refresh_interval_seconds: number
  patrol_discovery_interval_seconds: number
  patrol_batch_size: number
}

const payload = ref<AdminSettingsPayload | null>(null)
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const secrets = reactive({ model: '', bocha: '', serper: '' })
const draft = reactive<SettingsDraft>({
  model_provider: '',
  model_name: '',
  model_api_url: '',
  model_timeout_seconds: 180,
  search_provider: 'bocha',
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
})
const isModelSection = computed(() => props.section === 'model')
const readOnly = computed(
  () => !payload.value || !payload.value.writable || !payload.value.config_file,
)

let controller: AbortController | undefined

function fillDraft(data: AdminSettingsPayload['settings']) {
  Object.assign(draft, {
    model_provider: data.model.provider,
    model_name: data.model.name,
    model_api_url: data.model.api_url,
    model_timeout_seconds: data.model.timeout_seconds,
    search_provider: data.source_discovery.search_provider === 'serper' ? 'serper' : 'bocha',
    search_api_url: data.source_discovery.search_api_url,
    search_timeout_seconds: data.source_discovery.search_timeout_seconds,
    search_max_results: data.source_discovery.search_max_results,
    crawler_enabled: data.source_discovery.crawler_enabled,
    crawler_max_pages: data.source_discovery.crawler_max_pages,
    crawler_per_host_delay_seconds: data.source_discovery.crawler_per_host_delay_seconds,
    crawler_max_candidates_per_site: data.source_discovery.crawler_max_candidates_per_site,
    patrol_tick_seconds: data.source_discovery.patrol_tick_seconds,
    patrol_refresh_interval_seconds: data.source_discovery.patrol_refresh_interval_seconds,
    patrol_discovery_interval_seconds: data.source_discovery.patrol_discovery_interval_seconds,
    patrol_batch_size: data.source_discovery.patrol_batch_size,
  })
  secrets.model = ''
  secrets.bocha = ''
  secrets.serper = ''
}

async function load() {
  controller?.abort()
  const request = new AbortController()
  controller = request
  loading.value = true
  error.value = ''
  try {
    const data = await readAdminSettings(request.signal)
    payload.value = data
    fillDraft(data.settings)
  } catch (cause) {
    if (!request.signal.aborted) error.value = adminError(cause)
  } finally {
    if (controller === request) loading.value = false
  }
}

function numericInputsValid() {
  const values: Array<[number, number, number | null, string]> = isModelSection.value
    ? [[Number(draft.model_timeout_seconds), 0.1, null, '模型超时']]
    : [
        [Number(draft.search_timeout_seconds), 0.1, null, '搜索超时'],
        [Number(draft.search_max_results), 1, 50, '搜索结果数'],
        [Number(draft.crawler_max_pages), 1, 10, '爬虫分页数'],
        [Number(draft.crawler_per_host_delay_seconds), 0, null, '单主机间隔'],
        [Number(draft.crawler_max_candidates_per_site), 1, 100, '单站点候选数'],
        [Number(draft.patrol_tick_seconds), 1, null, '巡检 tick 间隔'],
        [Number(draft.patrol_refresh_interval_seconds), 1, null, '来源刷新间隔'],
        [Number(draft.patrol_discovery_interval_seconds), 1, null, '巡检查找间隔'],
        [Number(draft.patrol_batch_size), 1, 200, '巡检批次大小'],
      ]
  for (const [value, min, max, label] of values) {
    if (!Number.isFinite(value) || value < min || (max !== null && value > max)) {
      error.value = `${label}须为${min}${max !== null ? `–${max}` : ' 以上'}之间的数值。`
      return false
    }
  }
  return true
}

async function save() {
  if (readOnly.value || saving.value) return
  error.value = ''
  notice.value = ''
  if (!numericInputsValid()) return
  let input: AdminSettingsInput
  if (isModelSection.value) {
    const model: ModelSettingsInput = {
      provider: draft.model_provider.trim(),
      name: draft.model_name.trim(),
      api_url: draft.model_api_url.trim(),
      timeout_seconds: Number(draft.model_timeout_seconds),
    }
    if (secrets.model.trim()) model.api_key = secrets.model.trim()
    input = { model }
  } else {
    const sourceDiscovery: SourceDiscoverySettingsInput = {
      search_provider: draft.search_provider,
      search_api_url: draft.search_api_url.trim(),
      search_timeout_seconds: Number(draft.search_timeout_seconds),
      search_max_results: Number(draft.search_max_results),
      crawler_enabled: draft.crawler_enabled,
      crawler_max_pages: Number(draft.crawler_max_pages),
      crawler_per_host_delay_seconds: Number(draft.crawler_per_host_delay_seconds),
      crawler_max_candidates_per_site: Number(draft.crawler_max_candidates_per_site),
      patrol_tick_seconds: Number(draft.patrol_tick_seconds),
      patrol_refresh_interval_seconds: Number(draft.patrol_refresh_interval_seconds),
      patrol_discovery_interval_seconds: Number(draft.patrol_discovery_interval_seconds),
      patrol_batch_size: Number(draft.patrol_batch_size),
    }
    if (secrets.bocha.trim()) sourceDiscovery.bocha_api_key = secrets.bocha.trim()
    if (secrets.serper.trim()) sourceDiscovery.serper_api_key = secrets.serper.trim()
    input = { source_discovery: sourceDiscovery }
  }
  saving.value = true
  try {
    const data = await updateAdminSettings(input, new AbortController().signal)
    payload.value = data
    fillDraft(data.settings)
    notice.value = isModelSection.value
      ? '配置已保存，下一次模型调用立即使用新配置。'
      : '配置已保存，新的查找与巡检任务立即使用新配置。'
  } catch (cause) {
    error.value = adminError(cause)
  } finally {
    saving.value = false
  }
}

onMounted(load)
onUnmounted(() => controller?.abort())
</script>

<template>
  <section class="admin-page business-module" data-testid="admin-settings">
    <div class="page-header admin-heading">
      <div>
        <h1>{{ isModelSection ? '模型服务' : '搜索与抓取' }}</h1>
      </div>
    </div>

    <StatePanel
      v-if="loading && !payload"
      kind="loading"
      title="正在读取运行配置"
      description="请稍候，正在连接配置服务。"
    />
    <StatePanel
      v-else-if="error && !payload"
      kind="error"
      title="无法读取运行配置"
      :description="error"
      retry
      @retry="load"
    />
    <template v-else-if="payload">
      <ElAlert
        v-if="!payload.config_file"
        type="warning"
        :closable="false"
        title="未启用运行配置文件"
      >
        设置 `OFFERPILOT_CONFIG_FILE` 并重启服务后，才能在这里修改配置。
      </ElAlert>
      <ElAlert v-else-if="!payload.writable" type="warning" :closable="false" title="配置文件只读">
        当前配置文件不可写，以下设置仅供查看。请检查文件权限后重新读取。
      </ElAlert>

      <form class="settings-form" @submit.prevent="save">
        <fieldset v-if="isModelSection" :disabled="readOnly || saving">
          <div class="settings-grid">
            <label for="settings-model-provider">
              <span>模型服务商</span>
              <ElInput
                id="settings-model-provider"
                v-model="draft.model_provider"
                placeholder="例如 OpenAI 兼容模型服务"
              />
            </label>
            <label for="settings-model-name">
              <span>模型名称</span>
              <ElInput
                id="settings-model-name"
                v-model="draft.model_name"
                placeholder="例如 gpt-4.1-mini"
              />
            </label>
            <label for="settings-model-url">
              <span>接口地址</span>
              <ElInput
                id="settings-model-url"
                v-model="draft.model_api_url"
                placeholder="例如 https://api.example.com/v1"
              />
            </label>
            <label for="settings-model-key">
              <span>API Key</span>
              <ElInput
                id="settings-model-key"
                v-model="secrets.model"
                type="password"
                show-password
                autocomplete="off"
                :placeholder="
                  payload?.settings.model.api_key_configured ? '已配置，留空保持不变' : '未配置'
                "
              />
            </label>
            <label for="settings-model-timeout">
              <span>模型超时（秒）</span>
              <input
                id="settings-model-timeout"
                v-model.number="draft.model_timeout_seconds"
                type="number"
                min="0.1"
                step="0.1"
              />
            </label>
          </div>
        </fieldset>

        <fieldset v-if="!isModelSection" :disabled="readOnly || saving">
          <legend>搜索服务</legend>
          <div class="settings-grid">
            <label for="settings-provider">
              <span>搜索服务</span>
              <select id="settings-provider" v-model="draft.search_provider">
                <option value="bocha">博查</option>
                <option value="serper">Serper</option>
              </select>
            </label>
            <label for="settings-search-url">
              <span>搜索接口地址</span>
              <ElInput
                id="settings-search-url"
                v-model="draft.search_api_url"
                placeholder="留空使用服务默认地址"
              />
            </label>
            <label for="settings-bocha-key">
              <span>博查 API Key</span>
              <ElInput
                id="settings-bocha-key"
                v-model="secrets.bocha"
                type="password"
                show-password
                autocomplete="off"
                :placeholder="
                  payload?.settings.source_discovery.bocha_api_key_configured
                    ? '已配置，留空保持不变'
                    : '未配置'
                "
              />
            </label>
            <label for="settings-serper-key">
              <span>Serper API Key</span>
              <ElInput
                id="settings-serper-key"
                v-model="secrets.serper"
                type="password"
                show-password
                autocomplete="off"
                :placeholder="
                  payload?.settings.source_discovery.serper_api_key_configured
                    ? '已配置，留空保持不变'
                    : '未配置'
                "
              />
            </label>
            <label for="settings-search-timeout">
              <span>搜索超时（秒）</span>
              <input
                id="settings-search-timeout"
                v-model.number="draft.search_timeout_seconds"
                type="number"
                min="0.1"
                step="0.1"
              />
            </label>
            <label for="settings-search-results">
              <span>单次搜索结果数</span>
              <input
                id="settings-search-results"
                v-model.number="draft.search_max_results"
                type="number"
                min="1"
                max="50"
                step="1"
              />
            </label>
          </div>
        </fieldset>

        <fieldset v-if="!isModelSection" :disabled="readOnly || saving">
          <legend>官方站点爬虫</legend>
          <div class="settings-grid">
            <label class="settings-switch" for="settings-crawler-enabled">
              <ElSwitch
                id="settings-crawler-enabled"
                v-model="draft.crawler_enabled"
                :disabled="readOnly || saving"
              />
              <span>启用官方站点爬虫</span>
            </label>
            <label for="settings-crawler-pages">
              <span>单站点分页上限</span>
              <input
                id="settings-crawler-pages"
                v-model.number="draft.crawler_max_pages"
                type="number"
                min="1"
                max="10"
                step="1"
              />
            </label>
            <label for="settings-crawler-delay">
              <span>单主机请求间隔（秒）</span>
              <input
                id="settings-crawler-delay"
                v-model.number="draft.crawler_per_host_delay_seconds"
                type="number"
                min="0"
                step="0.1"
              />
            </label>
            <label for="settings-crawler-candidates">
              <span>单站点候选上限</span>
              <input
                id="settings-crawler-candidates"
                v-model.number="draft.crawler_max_candidates_per_site"
                type="number"
                min="1"
                max="100"
                step="1"
              />
            </label>
          </div>
        </fieldset>

        <fieldset v-if="!isModelSection" :disabled="readOnly || saving">
          <legend>定时巡检</legend>
          <div class="settings-grid">
            <label for="settings-patrol-tick">
              <span>巡检 tick 间隔（秒）</span>
              <input
                id="settings-patrol-tick"
                v-model.number="draft.patrol_tick_seconds"
                type="number"
                min="1"
                step="1"
              />
            </label>
            <label for="settings-patrol-refresh">
              <span>来源刷新间隔（秒）</span>
              <input
                id="settings-patrol-refresh"
                v-model.number="draft.patrol_refresh_interval_seconds"
                type="number"
                min="1"
                step="1"
              />
            </label>
            <label for="settings-patrol-discovery">
              <span>巡检查找间隔（秒）</span>
              <input
                id="settings-patrol-discovery"
                v-model.number="draft.patrol_discovery_interval_seconds"
                type="number"
                min="1"
                step="1"
              />
            </label>
            <label for="settings-patrol-batch">
              <span>单批事项上限</span>
              <input
                id="settings-patrol-batch"
                v-model.number="draft.patrol_batch_size"
                type="number"
                min="1"
                max="200"
                step="1"
              />
            </label>
          </div>
        </fieldset>

        <p v-if="notice" role="status" class="settings-notice">{{ notice }}</p>
        <p v-if="error" role="alert" class="error-text" data-testid="admin-settings-error">
          {{ error }}
        </p>
        <div class="form-actions">
          <ElButton
            type="primary"
            native-type="submit"
            :loading="saving"
            :disabled="readOnly"
            data-testid="settings-save"
            >保存配置</ElButton
          >
          <ElButton :disabled="saving" @click="load">放弃修改并重新读取</ElButton>
        </div>
      </form>
    </template>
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

.config-path {
  color: var(--page2-muted);
  font-size: var(--text-small);
  overflow-wrap: anywhere;
}

.config-path code {
  font-family: var(--font-mono);
}

.settings-form {
  display: grid;
  gap: var(--space-4);
  margin-top: var(--space-2);
}

.settings-form fieldset {
  display: grid;
  gap: var(--space-3);
  min-width: 0;
  margin: 0;
  padding: var(--space-5);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
  background: var(--surface);
}

.settings-form legend {
  padding-inline: var(--space-2);
  font-family: var(--font-display);
  font-size: 1.0625rem;
  font-weight: 600;
}

.settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3) var(--space-5);
}

.settings-grid label {
  display: grid;
  gap: var(--space-1);
  min-width: 0;
}

.settings-grid label > span:first-child {
  font-size: var(--text-label);
  font-weight: 600;
}

.settings-grid input[type='number'] {
  width: 100%;
  min-height: 40px;
  padding: 8px 12px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: inherit;
  font: inherit;
  font-size: var(--text-label);
}

.settings-grid input[type='number']:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 1px;
}

.settings-switch {
  display: flex !important;
  align-items: center;
  align-self: end;
  min-height: 40px;
  gap: var(--space-2);
  font-size: var(--text-label);
  font-weight: 600;
}

.settings-notice {
  color: var(--detail-ink);
  font-size: var(--text-small);
}

@media (max-width: 760px) {
  .settings-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
