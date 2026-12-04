<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElAlert, ElButton, ElInput, ElSwitch } from 'element-plus'
import StatePanel from '../../shared/ui/StatePanel.vue'
import SettingsRow from '../settings/SettingsRow.vue'
import SettingsSection from '../settings/SettingsSection.vue'
import SettingsView from '../settings/SettingsView.vue'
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
  <SettingsView
    :title="isModelSection ? '模型服务' : '搜索与抓取'"
    :description="
      isModelSection
        ? '配置模型服务商与调用参数，保存后下一次模型调用生效。'
        : '配置搜索服务、官方站点爬虫与定时巡检，保存后新的查找与巡检任务生效。'
    "
    data-testid="admin-settings"
  >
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
        <SettingsSection v-if="isModelSection" title="模型服务">
          <SettingsRow title="模型服务商" description="调用模型的服务提供方名称。">
            <ElInput
              id="settings-model-provider"
              v-model="draft.model_provider"
              class="row-input"
              aria-label="模型服务商"
              placeholder="例如 OpenAI 兼容模型服务"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="模型名称" description="请求时使用的模型标识。">
            <ElInput
              id="settings-model-name"
              v-model="draft.model_name"
              class="row-input"
              aria-label="模型名称"
              placeholder="例如 gpt-4.1-mini"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="接口地址" description="OpenAI 兼容接口的根地址。">
            <ElInput
              id="settings-model-url"
              v-model="draft.model_api_url"
              class="row-input"
              aria-label="接口地址"
              placeholder="例如 https://api.example.com/v1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="API Key" description="只写不读，留空保持现有密钥。">
            <ElInput
              id="settings-model-key"
              v-model="secrets.model"
              class="row-input"
              aria-label="模型 API Key"
              type="password"
              show-password
              autocomplete="off"
              :placeholder="
                payload?.settings.model.api_key_configured ? '已配置，留空保持不变' : '未配置'
              "
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="模型超时（秒）" description="单次模型调用的时限。">
            <input
              id="settings-model-timeout"
              v-model.number="draft.model_timeout_seconds"
              class="row-number"
              aria-label="模型超时（秒）"
              type="number"
              min="0.1"
              step="0.1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
        </SettingsSection>

        <SettingsSection v-if="!isModelSection" title="搜索服务">
          <SettingsRow title="搜索服务" description="供查找公开通知使用的搜索服务。">
            <select
              id="settings-provider"
              v-model="draft.search_provider"
              class="row-select"
              aria-label="搜索服务"
              :disabled="readOnly || saving"
            >
              <option value="bocha">博查</option>
              <option value="serper">Serper</option>
            </select>
          </SettingsRow>
          <SettingsRow title="搜索接口地址" description="留空使用服务默认地址。">
            <ElInput
              id="settings-search-url"
              v-model="draft.search_api_url"
              class="row-input"
              aria-label="搜索接口地址"
              placeholder="留空使用服务默认地址"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="博查 API Key" description="只写不读，留空保持现有密钥。">
            <ElInput
              id="settings-bocha-key"
              v-model="secrets.bocha"
              class="row-input"
              aria-label="博查 API Key"
              type="password"
              show-password
              autocomplete="off"
              :placeholder="
                payload?.settings.source_discovery.bocha_api_key_configured
                  ? '已配置，留空保持不变'
                  : '未配置'
              "
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="Serper API Key" description="只写不读，留空保持现有密钥。">
            <ElInput
              id="settings-serper-key"
              v-model="secrets.serper"
              class="row-input"
              aria-label="Serper API Key"
              type="password"
              show-password
              autocomplete="off"
              :placeholder="
                payload?.settings.source_discovery.serper_api_key_configured
                  ? '已配置，留空保持不变'
                  : '未配置'
              "
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="搜索超时（秒）" description="单次搜索请求的时限。">
            <input
              id="settings-search-timeout"
              v-model.number="draft.search_timeout_seconds"
              class="row-number"
              aria-label="搜索超时（秒）"
              type="number"
              min="0.1"
              step="0.1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="单次搜索结果数" description="每次搜索返回的结果条数，1–50。">
            <input
              id="settings-search-results"
              v-model.number="draft.search_max_results"
              class="row-number"
              aria-label="单次搜索结果数"
              type="number"
              min="1"
              max="50"
              step="1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
        </SettingsSection>

        <SettingsSection v-if="!isModelSection" title="官方站点爬虫">
          <SettingsRow title="启用官方站点爬虫" description="关闭后停止按站点清单抓取公开页面。">
            <ElSwitch
              id="settings-crawler-enabled"
              v-model="draft.crawler_enabled"
              aria-label="启用官方站点爬虫"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="单站点分页上限" description="单个站点每次最多翻页数，1–10。">
            <input
              id="settings-crawler-pages"
              v-model.number="draft.crawler_max_pages"
              class="row-number"
              aria-label="单站点分页上限"
              type="number"
              min="1"
              max="10"
              step="1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow
            title="单主机请求间隔（秒）"
            description="同一主机的两次请求之间的等待时间。"
          >
            <input
              id="settings-crawler-delay"
              v-model.number="draft.crawler_per_host_delay_seconds"
              class="row-number"
              aria-label="单主机请求间隔（秒）"
              type="number"
              min="0"
              step="0.1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="单站点候选上限" description="单个站点单次最多保留的候选数，1–100。">
            <input
              id="settings-crawler-candidates"
              v-model.number="draft.crawler_max_candidates_per_site"
              class="row-number"
              aria-label="单站点候选上限"
              type="number"
              min="1"
              max="100"
              step="1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
        </SettingsSection>

        <SettingsSection v-if="!isModelSection" title="定时巡检">
          <SettingsRow title="巡检 tick 间隔（秒）" description="巡检任务的调度间隔。">
            <input
              id="settings-patrol-tick"
              v-model.number="draft.patrol_tick_seconds"
              class="row-number"
              aria-label="巡检 tick 间隔（秒）"
              type="number"
              min="1"
              step="1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="来源刷新间隔（秒）" description="已有来源的重新读取间隔。">
            <input
              id="settings-patrol-refresh"
              v-model.number="draft.patrol_refresh_interval_seconds"
              class="row-number"
              aria-label="来源刷新间隔（秒）"
              type="number"
              min="1"
              step="1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="巡检查找间隔（秒）" description="为新事项查找公开来源的间隔。">
            <input
              id="settings-patrol-discovery"
              v-model.number="draft.patrol_discovery_interval_seconds"
              class="row-number"
              aria-label="巡检查找间隔（秒）"
              type="number"
              min="1"
              step="1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
          <SettingsRow title="单批事项上限" description="每批处理的事项数，1–200。">
            <input
              id="settings-patrol-batch"
              v-model.number="draft.patrol_batch_size"
              class="row-number"
              aria-label="单批事项上限"
              type="number"
              min="1"
              max="200"
              step="1"
              :disabled="readOnly || saving"
            />
          </SettingsRow>
        </SettingsSection>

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
  </SettingsView>
</template>

<style scoped>
.settings-form {
  display: grid;
  gap: var(--space-6);
  min-width: 0;
}

.row-input {
  width: 360px;
  max-width: 100%;
}

.row-number {
  width: 180px;
  max-width: 100%;
  min-height: 40px;
  padding: 8px 12px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: inherit;
  font: inherit;
  font-size: var(--text-label);
}

.row-number:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 1px;
}

.row-select {
  width: 180px;
  max-width: 100%;
  min-height: 40px;
  padding: 0 12px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: var(--page2-ink);
  font: inherit;
  font-size: var(--text-label);
}

.row-select:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 1px;
}

.settings-notice {
  margin: 0;
  color: var(--detail-ink);
  font-size: var(--text-small);
}

@media (max-width: 720px) {
  .row-input,
  .row-number,
  .row-select {
    width: 100%;
  }
}
</style>
