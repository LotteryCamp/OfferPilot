<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { ElButton, ElInput, ElSwitch, ElTag } from 'element-plus'
import type { Matter } from '../matters/types'
import AppIcon from '../../shared/ui/AppIcon.vue'
import { displayDate, safeSourceUrl } from './presentation'
import {
  DISCOVERY_KEYWORD_LENGTH,
  DISCOVERY_KEYWORD_LIMIT,
  addDiscoveryKeyword,
  discoveryDecisionLabels,
  discoveryError,
  discoveryStat,
  discoveryStatusLabels,
  discoveryTriggerLabels,
  isActiveDiscovery,
  normalizeDiscoveryKeyword,
  readDiscoveries,
  readDiscovery,
  setPatrol,
  startDiscovery,
} from './discovery'
import type { DiscoveryItem, DiscoveryRun } from './discovery'

const props = defineProps<{ matter: Matter }>()
const emit = defineEmits<{ changed: []; selectSource: [id: string] }>()

const latest = ref<DiscoveryRun | null>(null)
const loading = ref(false)
const starting = ref(false)
const error = ref('')
const notice = ref('')
const keywordDraft = ref('')
const keywordError = ref('')
const keywords = ref<string[]>([])
const patrolEnabled = ref(props.matter.patrol_enabled)
const patrolSaving = ref(false)

const matterId = computed(() => props.matter.id)
const active = computed(() => latest.value !== null && isActiveDiscovery(latest.value.status))
const registeredCount = computed(() =>
  latest.value ? discoveryStat(latest.value, 'registered') : 0,
)
const providerLabels: Record<string, string> = {
  bocha: '博查搜索',
  serper: 'Serper 搜索',
  crawler: '官方站点爬虫',
  mixed: '混合通道',
}
const querySourceLabels: Record<string, string> = {
  structured: '结构化查询',
  model: '模型扩展',
}

let generation = 0
let controller: AbortController | undefined
let timer: ReturnType<typeof setTimeout> | undefined
let pendingOperationId: string | null = null

function cancel() {
  generation++
  controller?.abort()
  controller = undefined
  if (timer) clearTimeout(timer)
  timer = undefined
}

function schedule(ticket: number) {
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => {
    timer = undefined
    if (ticket === generation) void load(ticket, true)
  }, 2000)
}

async function load(ticket = ++generation, quiet = false) {
  const id = matterId.value
  if (!id) return
  controller?.abort()
  const request = new AbortController()
  controller = request
  if (!quiet) loading.value = true
  try {
    const runs = await readDiscoveries(id, request.signal)
    if (ticket !== generation) return
    const first = runs[0]
    if (!first) {
      latest.value = null
      return
    }
    const detail = await readDiscovery(id, first.id, request.signal)
    if (ticket !== generation) return
    latest.value = detail
    if (discoveryStat(detail, 'registered') > 0) emit('changed')
    if (isActiveDiscovery(detail.status)) schedule(ticket)
  } catch (cause) {
    if (ticket === generation && !request.signal.aborted) error.value = discoveryError(cause)
  } finally {
    if (ticket === generation) loading.value = false
  }
}

async function start() {
  if (starting.value || loading.value || active.value) return
  if (props.matter.scope_year === null) {
    error.value = '事项适用年度未填写，无法限定查找范围。'
    return
  }
  error.value = ''
  notice.value = ''
  keywordError.value = ''
  const id = matterId.value
  const ticket = ++generation
  controller?.abort()
  const request = new AbortController()
  controller = request
  starting.value = true
  try {
    pendingOperationId ??= crypto.randomUUID()
    const run = await startDiscovery(
      id,
      { operation_id: pendingOperationId, keywords: keywords.value },
      request.signal,
    )
    if (ticket !== generation) return
    pendingOperationId = null
    latest.value = run
    notice.value = '查找已排队，完成后会显示候选与登记结果。'
    if (isActiveDiscovery(run.status)) schedule(ticket)
    else void load(ticket, true)
  } catch (cause) {
    if (ticket === generation) error.value = discoveryError(cause)
  } finally {
    if (ticket === generation) starting.value = false
  }
}

function addKeyword() {
  const raw = keywordDraft.value
  if (!raw.trim()) return
  const normalized = normalizeDiscoveryKeyword(raw)
  if (!normalized) {
    keywordError.value = `每个关键词须为 1–${DISCOVERY_KEYWORD_LENGTH} 个字符。`
    return
  }
  if (keywords.value.includes(normalized)) {
    keywordError.value = '这个关键词已经添加。'
    return
  }
  if (keywords.value.length >= DISCOVERY_KEYWORD_LIMIT) {
    keywordError.value = `最多补充 ${DISCOVERY_KEYWORD_LIMIT} 个关键词。`
    return
  }
  keywords.value = addDiscoveryKeyword(keywords.value, raw)
  keywordDraft.value = ''
  keywordError.value = ''
}

function removeKeyword(index: number) {
  keywords.value = keywords.value.filter((_, position) => position !== index)
  keywordError.value = ''
}

function openRegisteredSource(item: DiscoveryItem) {
  if (item.source_id) emit('selectSource', item.source_id)
}

async function togglePatrol(value: string | number | boolean) {
  const enabled = value === true
  const previous = patrolEnabled.value
  patrolEnabled.value = enabled
  patrolSaving.value = true
  error.value = ''
  try {
    await setPatrol(matterId.value, enabled, new AbortController().signal)
    notice.value = enabled ? '已开启定时巡检。' : '已关闭定时巡检。'
    emit('changed')
  } catch (cause) {
    patrolEnabled.value = previous
    error.value = discoveryError(cause)
  } finally {
    patrolSaving.value = false
  }
}

watch(
  matterId,
  () => {
    cancel()
    latest.value = null
    loading.value = false
    starting.value = false
    error.value = ''
    notice.value = ''
    keywords.value = []
    keywordDraft.value = ''
    keywordError.value = ''
    patrolEnabled.value = props.matter.patrol_enabled
    pendingOperationId = null
    void load()
  },
  { immediate: true },
)

watch(
  () => props.matter.patrol_enabled,
  (value) => {
    if (!patrolSaving.value) patrolEnabled.value = value
  },
)

onUnmounted(cancel)
</script>

<template>
  <section class="panel discovery-panel" data-testid="source-discovery">
    <div class="section-heading discovery-head">
      <div>
        <h3>自动查找官方通知</h3>
        <p class="muted">
          按事项中的学校、学院与年度检索官方页面，高相关结果登记为来源后可直接分析。
        </p>
      </div>
      <span
        v-if="latest"
        class="discovery-status"
        :data-status="latest.status"
        data-testid="discovery-status"
      >
        {{ discoveryStatusLabels[latest.status] }}
      </span>
    </div>

    <div class="discovery-keywords">
      <label for="discovery-keyword">补充关键词</label>
      <div class="discovery-keyword-row">
        <ElInput
          id="discovery-keyword"
          v-model="keywordDraft"
          data-testid="discovery-keyword"
          :maxlength="DISCOVERY_KEYWORD_LENGTH"
          placeholder="输入后按回车添加，例如：计算机学院"
          :disabled="starting || active"
          @keyup.enter="addKeyword"
        />
        <ElButton :disabled="starting || active" @click="addKeyword">添加</ElButton>
      </div>
      <div v-if="keywords.length" class="discovery-tags">
        <ElTag
          v-for="(keyword, index) in keywords"
          :key="keyword"
          closable
          :disable-transitions="true"
          @close="removeKeyword(index)"
        >
          {{ keyword }}
        </ElTag>
      </div>
      <p class="muted discovery-keyword-hint">
        事项中的学校、学院、年度和已保存关键词会自动纳入查询；此处仅补充本次查找。
      </p>
      <p v-if="keywordError" class="field-error" role="alert">{{ keywordError }}</p>
    </div>

    <div class="form-actions discovery-actions">
      <ElButton
        type="primary"
        data-testid="discovery-start"
        :disabled="active || loading"
        :loading="starting"
        @click="start"
      >
        {{ active ? '正在自动查找…' : latest ? '重新自动查找' : '自动查找官方通知' }}
      </ElButton>
      <ElButton
        data-testid="discovery-refresh"
        :disabled="starting"
        :loading="loading"
        @click="load()"
      >
        刷新查找结果
      </ElButton>
    </div>
    <p v-if="notice" role="status" class="discovery-notice">{{ notice }}</p>
    <p v-if="error" role="alert" class="error-text" data-testid="discovery-error">{{ error }}</p>

    <section v-if="latest" class="discovery-run" data-testid="discovery-run">
      <div class="discovery-run-meta">
        <span>{{ discoveryTriggerLabels[latest.trigger] }}</span>
        <span>{{ displayDate(latest.created_at) }}</span>
        <span>{{ providerLabels[latest.provider] ?? latest.provider }}</span>
      </div>
      <p class="discovery-stats">
        查询 <strong>{{ discoveryStat(latest, 'queries') }}</strong> · 候选
        <strong>{{ discoveryStat(latest, 'candidates') }}</strong> · 已登记
        <strong>{{ registeredCount }}</strong> · 未采纳
        <strong>{{ discoveryStat(latest, 'rejected') }}</strong> · 读取失败
        <strong>{{ discoveryStat(latest, 'read_failed') }}</strong>
      </p>
      <p v-if="active" role="status" class="muted">
        查找仍在执行，页面每 2 秒刷新一次；离开页面不会停止后台任务。
      </p>
      <p v-if="latest.error" role="alert" class="error-text">
        {{ latest.error.message }}（{{ latest.error.code }}）
      </p>
      <details v-if="latest.queries.length" class="discovery-queries">
        <summary>查看本次查询（{{ latest.queries.length }}）</summary>
        <ul>
          <li v-for="(query, index) in latest.queries" :key="`${query.text}-${index}`">
            <span>{{ query.text }}</span>
            <span class="muted">{{
              querySourceLabels[query.source] ?? query.source ?? '来源待识别'
            }}</span>
          </li>
        </ul>
      </details>
      <p v-if="registeredCount > 0" class="discovery-registered">
        已登记 {{ registeredCount }} 个来源，可在下方“来源文件”中查看和分析。
      </p>
      <p v-else-if="!active && !latest.items.length" class="muted">
        本次查找没有返回候选。可以补充关键词后重新查找，或直接读取官方通知链接。
      </p>
      <ul v-if="latest.items.length" class="discovery-items" data-testid="discovery-items">
        <li v-for="item in latest.items" :key="item.id" :data-decision="item.decision">
          <div class="discovery-item-head">
            <span class="discovery-decision" :data-decision="item.decision">
              {{ discoveryDecisionLabels[item.decision] }}
            </span>
            <span class="muted">{{ item.provider }} · 第 {{ item.rank }} 位</span>
          </div>
          <a
            v-if="safeSourceUrl(item.url)"
            :href="safeSourceUrl(item.url) ?? undefined"
            target="_blank"
            rel="noopener noreferrer"
            class="discovery-item-title"
            >{{ item.title || item.url }} <AppIcon name="external" :size="13"
          /></a>
          <span v-else class="discovery-item-title">{{ item.title || item.url }}</span>
          <p v-if="item.reason" class="muted">未采纳原因：{{ item.reason }}</p>
          <p v-if="item.read_error_code" class="muted">读取失败：{{ item.read_error_code }}</p>
          <ElButton
            v-if="item.decision === 'registered' && item.source_id"
            text
            class="discovery-open-source"
            @click="openRegisteredSource(item)"
            >查看已登记来源</ElButton
          >
        </li>
      </ul>
    </section>

    <div class="discovery-patrol">
      <div>
        <strong>定时巡检</strong>
        <p class="muted">开启后定期检查已登记来源，并自动查找新的公开通知。</p>
      </div>
      <ElSwitch
        :model-value="patrolEnabled"
        data-testid="discovery-patrol"
        :loading="patrolSaving"
        :disabled="patrolSaving || !matterId"
        @change="togglePatrol"
      />
    </div>
  </section>
</template>

<style scoped>
.discovery-panel {
  display: grid;
  gap: var(--space-3);
}

.discovery-head {
  align-items: flex-start;
  gap: var(--space-3);
}

.discovery-head h3 {
  margin: 0;
}

.discovery-head p {
  margin: var(--space-1) 0 0;
  max-width: 68ch;
  font-size: var(--text-small);
}

.discovery-status {
  flex: 0 0 auto;
  padding: var(--space-1) var(--space-3);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-pill);
  background: var(--surface-muted);
  color: var(--page2-muted);
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.discovery-status[data-status='queued'],
.discovery-status[data-status='running'] {
  border-color: var(--review-line);
  background: var(--page2-lavender);
  color: var(--page2-brand);
}

.discovery-status[data-status='succeeded'] {
  border-color: var(--success-line);
  background: var(--success-bg);
  color: var(--success-ink);
}

.discovery-status[data-status='partial'] {
  border-color: var(--warning-line);
  background: var(--warning-bg);
  color: var(--warning-ink);
}

.discovery-status[data-status='failed'],
.discovery-status[data-status='interrupted'] {
  border-color: var(--danger-line);
  background: var(--danger-bg);
  color: var(--danger-ink);
}

.discovery-keywords {
  display: grid;
  gap: var(--space-2);
  padding-top: var(--space-3);
  border-top: 1px solid var(--page2-line);
}

.discovery-keywords label {
  font-size: var(--text-label);
  font-weight: 600;
}

.discovery-keyword-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}

.discovery-keyword-row .el-input {
  flex: 1 1 220px;
  min-width: 0;
}

.discovery-tags {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.discovery-keyword-hint {
  font-size: var(--text-small);
}

.discovery-actions {
  margin-top: 0;
}

.discovery-notice {
  color: var(--detail-ink);
  font-size: var(--text-small);
}

.discovery-run {
  display: grid;
  gap: var(--space-2);
  padding-top: var(--space-3);
  border-top: 1px solid var(--page2-line);
}

.discovery-run-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-4);
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.discovery-stats {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1) var(--space-2);
  font-size: var(--text-small);
}

.discovery-stats strong {
  color: var(--page2-ink);
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.discovery-queries {
  padding-top: var(--space-2);
  border-top: 1px solid var(--page2-line);
}

.discovery-queries summary {
  min-height: 40px;
  padding-block: var(--space-2);
  font-size: var(--text-label);
  font-weight: 600;
}

.discovery-queries ul {
  display: grid;
  gap: var(--space-1);
  margin: 0;
  padding: 0;
  list-style: none;
}

.discovery-queries li {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-2) 0;
  border-top: 1px dashed var(--page2-line);
  font-size: var(--text-small);
}

.discovery-registered {
  color: var(--success-ink);
  font-size: var(--text-small);
}

.discovery-items {
  display: grid;
  gap: var(--space-2);
  max-height: 420px;
  margin: 0;
  padding: 0;
  overflow: auto;
  list-style: none;
}

.discovery-items li {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-3);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
}

.discovery-item-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-small);
}

.discovery-decision {
  padding: 1px var(--space-2);
  border-radius: var(--radius-pill);
  background: var(--surface-muted);
  color: var(--page2-muted);
  font-size: var(--text-micro);
  font-weight: 600;
}

.discovery-decision[data-decision='registered'] {
  background: var(--success-bg);
  color: var(--success-ink);
}

.discovery-decision[data-decision='rejected'],
.discovery-decision[data-decision='read_failed'] {
  background: var(--danger-bg);
  color: var(--danger-ink);
}

.discovery-item-title {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  min-width: 0;
  color: var(--page2-ink);
  font-size: var(--text-label);
  font-weight: 600;
  overflow-wrap: anywhere;
}

.discovery-items p {
  margin: 0;
  font-size: var(--text-small);
}

.discovery-open-source {
  justify-self: start;
  min-height: 32px;
  padding-block: 4px;
}

.discovery-patrol {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2) var(--space-4);
  margin-top: var(--space-2);
  padding-top: var(--space-3);
  border-top: 1px solid var(--page2-line);
}

.discovery-patrol p {
  margin: var(--space-1) 0 0;
  font-size: var(--text-small);
}
</style>
