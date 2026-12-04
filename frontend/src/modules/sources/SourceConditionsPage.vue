<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { ElAlert, ElButton, ElEmpty, ElSkeleton } from 'element-plus'
import type { Matter } from '../matters/types'
import RequirementList from './RequirementList.vue'
import SourceDiscoveryPanel from './SourceDiscoveryPanel.vue'
import SourceImport from './SourceImport.vue'
import RankingSupplement from './RankingSupplement.vue'
import AgentAnalysis from '../analysis/AgentAnalysis.vue'
import { AnalysisNotStartedError } from '../analysis/trigger'
import AppIcon from '../../shared/ui/AppIcon.vue'
import type { SourceReadResult } from './contracts'
import { useSourcesStore } from './store'
import {
  displayDate,
  initialSnapshot,
  isPdfSnapshot,
  nextSnapshotId,
  normalizeMatterId,
  safeSourceUrl,
  statusLabel,
} from './presentation'

const props = defineProps<{ matterId: string; matter: Matter }>()
const emit = defineEmits<{ changed: [] }>()
const store = useSourcesStore()
const { sources, loading, error, loadedAt } = storeToRefs(store)
const matterId = computed(() => normalizeMatterId(props.matterId))
const selectedSourceId = ref('')
const selectedSnapshotId = ref('')
const lastReadSource = ref<SourceReadResult | null>(null)
const analysisPanel = ref<InstanceType<typeof AgentAnalysis> | null>(null)
const rankingPanel = ref<InstanceType<typeof RankingSupplement> | null>(null)
const rankingDetails = ref<HTMLDetailsElement | null>(null)
const snapshotDetails = ref<HTMLDetailsElement | null>(null)
const selectedSource = computed(() =>
  sources.value.find((item) => item.id === selectedSourceId.value),
)
const selectedSnapshot = computed(() =>
  selectedSource.value?.snapshots.find((item) => item.id === selectedSnapshotId.value),
)
const selectedPdf = computed(() => {
  const source = selectedSource.value
  const latestSnapshot = lastReadSource.value?.snapshot ?? (source && initialSnapshot(source))
  return isPdfSnapshot(latestSnapshot) || isPdfSnapshot(selectedSnapshot.value)
})
const analysisSource = computed(() =>
  selectedPdf.value ? null : (lastReadSource.value?.source ?? selectedSource.value ?? null),
)
const pdfAnalysisHint = 'PDF 附件可回看原文和页码，请选择 HTML 通知进行分析。'
const snapshots = computed(() =>
  [...(selectedSource.value?.snapshots ?? [])].sort((a, b) => b.version_no - a.version_no),
)
const sourceUrl = computed(() => safeSourceUrl(selectedSource.value?.url ?? ''))
const requirementCount = computed(() =>
  sources.value.reduce(
    (total, item) =>
      total + item.snapshots.reduce((sum, version) => sum + version.requirements.length, 0),
    0,
  ),
)
const hasSelfCheck = computed(
  () => selectedSnapshot.value?.requirements.some((rule) => rule.self_check) ?? false,
)
const analyzedSnapshots = computed(
  () =>
    new Set(
      sources.value.flatMap((source) =>
        source.snapshots
          .filter((snapshot) => snapshot.requirements.length > 0)
          .map((snapshot) => `${source.id}/${snapshot.id}`),
      ),
    ),
)

watch(
  matterId,
  (id) => {
    selectedSourceId.value = ''
    selectedSnapshotId.value = ''
    lastReadSource.value = null
    if (id) void store.load(id)
    else store.cancel()
  },
  { immediate: true },
)

watch(sources, (items) => {
  lastReadSource.value = null
  if (!items.some((item) => item.id === selectedSourceId.value))
    selectedSourceId.value = items[0]?.id ?? ''
})

watch(selectedSource, (item, previous) => {
  selectedSnapshotId.value = nextSnapshotId(item, previous, selectedSnapshotId.value)
})
onUnmounted(store.cancel)

function reload() {
  if (matterId.value) void store.load(matterId.value)
}

function sourceRead(result: SourceReadResult) {
  lastReadSource.value = result
  selectedSourceId.value = result.source.id
  selectedSnapshotId.value = result.snapshot.id
  sourceChanged()
}

function sourceChanged() {
  reload()
  emit('changed')
}

async function recheckRanking(sourceId: string | null) {
  if (!sourceId)
    throw new AnalysisNotStartedError('保存排名前尚未选中来源，请选择来源后仅重新自查。')
  if (analysisSource.value?.id !== sourceId)
    throw new AnalysisNotStartedError('保存期间选中的来源已变化，请核对后仅重新自查。')
  if (!analysisPanel.value)
    throw new AnalysisNotStartedError('分析页面尚未就绪，请稍后仅重新自查。')
  return analysisPanel.value.startAfterRanking(sourceId)
}

function selectSource(id: string) {
  lastReadSource.value = null
  selectedSourceId.value = id
}

async function selectRegisteredSource(id: string) {
  const currentMatterId = matterId.value
  if (!currentMatterId) return
  if (!sources.value.some((item) => item.id === id)) await store.load(currentMatterId)
  if (sources.value.some((item) => item.id === id)) selectSource(id)
}

const availableSnapshots = computed(
  () =>
    new Set(
      sources.value.flatMap((item) => item.snapshots.map((version) => `${item.id}/${version.id}`)),
    ),
)

async function openEvidence(sourceId: string, snapshotId: string, pageLocator?: string) {
  if (!availableSnapshots.value.has(`${sourceId}/${snapshotId}`)) return
  selectSource(sourceId)
  selectedSnapshotId.value = snapshotId
  if (!pageLocator) return

  await nextTick()
  if (selectedSnapshot.value?.id !== snapshotId || !snapshotDetails.value) return
  snapshotDetails.value.open = true
  const position = selectedSnapshot.value.fragments.findIndex(
    (fragment) => fragment.locator_kind === 'page' && fragment.locator === pageLocator,
  )
  const fragment = snapshotDetails.value.querySelector<HTMLElement>(
    `[data-fragment-index="${position}"]`,
  )
  const target = fragment ?? snapshotDetails.value.querySelector('summary')
  target?.focus()
  target?.scrollIntoView({ block: 'center' })
}

async function openRanking() {
  if (!rankingDetails.value) return
  rankingDetails.value.open = true
  await nextTick()
  document.getElementById('ranking-rankPosition')?.focus()
  rankingDetails.value.scrollIntoView({ block: 'start', behavior: 'smooth' })
}

function onRankingSummaryClick(event: MouseEvent) {
  if (rankingDetails.value?.open) return
  event.preventDefault()
  void openRanking()
}

function closeRanking() {
  if (rankingDetails.value) rankingDetails.value.open = false
  document.querySelector<HTMLButtonElement>('[data-testid="ranking-open"]')?.focus()
}
</script>

<template>
  <section v-if="!matterId || matterId !== matter.id" class="card invalid-matter">
    <h2>事项标识无效</h2>
    <p>请从已有事项进入，或重新输入有效的事项标识。</p>
    <RouterLink to="/matters">返回事项工作台</RouterLink>
  </section>
  <div v-else class="business-module source-page" data-testid="sources-page">
    <div class="page-heading">
      <div>
        <h2>来源与条件</h2>
        <p class="muted">查看通知原文、适用范围与提取出的要求。</p>
      </div>
    </div>

    <section class="source-context" aria-label="当前来源与个人信息">
      <div>
        <span class="context-label">当前来源</span>
        <strong>
          {{
            rankingPanel?.saved
              ? `本人排名已保存 v${rankingPanel.saved.version_no}`
              : '先核对当前通知和适用范围'
          }}
        </strong>
        <p v-if="selectedPdf" role="status">{{ pdfAnalysisHint }}</p>
        <p v-else-if="selectedSnapshot">
          {{ selectedSnapshot.is_current ? '当前快照' : '历史快照' }} v{{
            selectedSnapshot.version_no
          }}
          · {{ selectedSource?.publisher }} · 下方按保存记录查看要求与自查结果
        </p>
        <p v-else>先读取公开通知，再核对来源并发起分析。</p>
      </div>
      <div v-if="analysisSource" class="module-actions">
        <a class="secondary-link" href="#source-analysis">分析当前来源</a>
      </div>
    </section>

    <div v-if="error" role="alert" class="read-error panel">
      <strong>读取未完成</strong>
      <p>{{ error }}</p>
      <p v-if="loadedAt">下方保留上次读取的资料（{{ displayDate(loadedAt) }}），可能已更新。</p>
      <ElButton type="primary" :loading="loading" @click="reload">重新读取</ElButton>
    </div>
    <section
      v-if="loading && !loadedAt"
      class="panel loading-panel"
      aria-live="polite"
      aria-busy="true"
    >
      <p>正在读取关联来源…</p>
      <ElSkeleton :rows="6" animated />
    </section>

    <div class="source-intake" :aria-busy="loading">
      <section class="source-stage" aria-labelledby="source-intake-title">
        <header class="stage-head">
          <span class="stage-no" aria-hidden="true">1</span>
          <div>
            <h2 id="source-intake-title">读取或选择通知</h2>
            <p class="stage-hint">读取官方通知，或在已关联来源中选择要核对的快照。</p>
          </div>
        </header>
        <SourceDiscoveryPanel
          :matter="matter"
          @changed="sourceChanged"
          @select-source="selectRegisteredSource"
        />
        <SourceImport :matter="matter" :analyzed-snapshots="analyzedSnapshots" @read="sourceRead" />
        <section v-if="loadedAt" class="panel source-list" aria-label="关联来源">
          <h3>来源文件</h3>
          <div class="summary-row">
            <span
              ><strong>{{ sources.length }}</strong> 个关联来源</span
            >
            <span
              ><strong>{{ requirementCount }}</strong> 条要求（含历史版本）</span
            >
            <span class="muted"
              >适用年度 {{ matter.scope_year ?? '未填写' }} · 最近读取
              {{ displayDate(loadedAt) }}</span
            >
          </div>
          <div v-if="sources.length" class="source-options">
            <button
              v-for="item in sources"
              :key="item.id"
              type="button"
              class="source-card"
              data-testid="source-card"
              :data-source-id="item.id"
              :class="{ selected: item.id === selectedSourceId }"
              :aria-pressed="item.id === selectedSourceId"
              @click="selectSource(item.id)"
            >
              <span class="source-name">
                <strong>{{ initialSnapshot(item)?.title || '未提供标题' }}</strong>
                <span>{{ item.publisher }}</span>
              </span>
              <span>
                {{ item.scope_year }} 年 · {{ item.snapshots.length }} 个版本 ·
                {{ statusLabel('lifecycle', item.status) }} ·
                {{ statusLabel('check', item.auto_check_status) }}
              </span>
            </button>
          </div>
        </section>
      </section>

      <section
        v-if="selectedSource || (loadedAt && !sources.length)"
        class="source-stage"
        aria-labelledby="source-detail-title"
      >
        <header class="stage-head">
          <span class="stage-no" aria-hidden="true">2</span>
          <div>
            <h2 id="source-detail-title">核对来源详情</h2>
            <p class="stage-hint">核对发布主体、适用范围与快照版本，原文依据按来源保存。</p>
          </div>
        </header>
        <section v-if="selectedSource" class="panel source-detail">
          <div class="section-heading">
            <div>
              <h3>{{ selectedSnapshot?.title || '未提供标题' }}</h3>
            </div>
            <a
              v-if="sourceUrl"
              :href="sourceUrl"
              target="_blank"
              rel="noopener noreferrer"
              class="external-link"
              >打开原网页 <AppIcon name="external" :size="14"
            /></a>
            <span v-else class="error-text">来源链接不可打开</span>
          </div>
          <dl class="metadata-grid">
            <div>
              <dt>发布主体</dt>
              <dd>{{ selectedSource.publisher }}</dd>
            </div>
            <div>
              <dt>适用年度</dt>
              <dd>{{ selectedSource.scope_year }}</dd>
            </div>
            <div class="wide">
              <dt>适用范围</dt>
              <dd>{{ selectedSource.scope || '未提供，需核对' }}</dd>
            </div>
            <div>
              <dt>来源状态</dt>
              <dd>{{ statusLabel('lifecycle', selectedSource.status) }}</dd>
            </div>
            <div>
              <dt>自动检查</dt>
              <dd>{{ statusLabel('check', selectedSource.auto_check_status) }}</dd>
            </div>
          </dl>

          <div class="version-bar">
            <label for="snapshot-version">查看快照</label>
            <select id="snapshot-version" v-model="selectedSnapshotId">
              <option v-for="version in snapshots" :key="version.id" :value="version.id">
                v{{ version.version_no }} · {{ version.is_current ? '当前版本' : '历史版本' }}
              </option>
            </select>
          </div>
          <details class="source-metadata">
            <summary>更多来源信息</summary>
            <dl class="metadata-grid">
              <div>
                <dt>来源性质</dt>
                <dd>{{ statusLabel('origin', selectedSource.roi_status) }}</dd>
              </div>
              <div>
                <dt>有效期</dt>
                <dd>
                  {{ selectedSource.valid_from || '未提供开始日' }} 至
                  {{ selectedSource.valid_to || '未提供结束日' }}
                </dd>
              </div>
              <div class="wide">
                <dt>原网页</dt>
                <dd class="break-text">{{ selectedSource.url }}</dd>
              </div>
            </dl>
          </details>
          <p v-if="!selectedSnapshot" class="muted">此来源尚无可查看的快照。</p>
          <template v-else>
            <ElAlert
              v-if="!selectedSnapshot.is_current"
              type="warning"
              :closable="false"
              title="正在查看历史版本，请留意其适用时间。"
            />
            <dl class="metadata-grid snapshot-metadata">
              <div>
                <dt>发布日期</dt>
                <dd>{{ displayDate(selectedSnapshot.published_date) }}</dd>
              </div>
              <div>
                <dt>获取时间</dt>
                <dd>{{ displayDate(selectedSnapshot.fetched_at) }}</dd>
              </div>
            </dl>
            <details ref="snapshotDetails" class="original-text">
              <summary>查看快照原文</summary>
              <pre>{{ selectedSnapshot.text || '此快照未提供原文正文。' }}</pre>
              <div
                v-for="(fragment, index) in selectedSnapshot.fragments"
                :key="index"
                class="evidence-block"
                :data-fragment-index="index"
                tabindex="-1"
              >
                <strong>{{ fragment.locator }}</strong>
                <blockquote>{{ fragment.quote || '未提供引文' }}</blockquote>
              </div>
              <details class="snapshot-technical">
                <summary>技术信息</summary>
                <dl class="metadata-grid">
                  <div>
                    <dt>快照标识</dt>
                    <dd>{{ selectedSnapshot.id }}</dd>
                  </div>
                  <div>
                    <dt>SHA-256</dt>
                    <dd>{{ selectedSnapshot.content_hash }}</dd>
                  </div>
                </dl>
              </details>
            </details>
          </template>
        </section>
        <section v-else class="panel">
          <ElEmpty description="当前事项暂无关联来源" :image-size="64">
            <p class="empty-description">读取通知后，关联来源将在这里显示；分析前可先查看原文。</p>
            <ElButton :loading="loading" @click="reload">刷新来源</ElButton>
          </ElEmpty>
        </section>
      </section>
    </div>

    <section class="source-stage" aria-labelledby="source-run-title">
      <header class="stage-head">
        <span class="stage-no" aria-hidden="true">3</span>
        <div>
          <h2 id="source-run-title">分析当前来源</h2>
          <p class="stage-hint">分析由你发起，运行状态与结果以服务端保存的记录为准。</p>
        </div>
      </header>
      <div id="source-analysis" class="analysis-section" tabindex="-1">
        <AgentAnalysis
          ref="analysisPanel"
          :matter="matter"
          :source="analysisSource"
          :auto-discoverable="!selectedPdf"
          :ranking-saving="rankingPanel?.writing ?? false"
          @changed="sourceChanged"
        />
      </div>
    </section>

    <section class="source-stage" aria-labelledby="source-review-title">
      <header class="stage-head">
        <span class="stage-no" aria-hidden="true">4</span>
        <div>
          <h2 id="source-review-title">查看自查与补充资料</h2>
          <p class="stage-hint">逐条查看要求、出处与本人条件自查，缺口可就地补充排名信息。</p>
        </div>
      </header>
      <div
        v-if="
          loadedAt && selectedSnapshot && (!selectedPdf || selectedSnapshot.requirements.length)
        "
        class="source-content"
      >
        <RequirementList
          :snapshot="selectedSnapshot"
          :available-snapshots="availableSnapshots"
          :ranking-confirmed-at="rankingPanel?.saved?.confirmed_at"
          :ranking-version="rankingPanel?.saved?.version_no"
          @open-evidence="openEvidence"
        />

        <aside class="panel personal-check">
          <h3>核对提示</h3>
          <p v-if="hasSelfCheck">
            自查按保存记录分开展示，默认查看最近保存的结果。自查仅供辅助核对，正式资格以官方认定为准。
          </p>
          <p v-else>当前展示通知中的要求，请先对照原文核对适用范围。</p>
          <ul>
            <li>适用年度、学院与批次是否吻合</li>
            <li>出处定位和原文是否齐全</li>
            <li>历史版本和待核对的要求</li>
          </ul>
        </aside>
      </div>
      <details ref="rankingDetails" class="ranking-disclosure" data-testid="ranking-disclosure">
        <summary data-testid="ranking-open" @click="onRankingSummaryClick">
          补充本人排名信息
        </summary>
        <RankingSupplement
          ref="rankingPanel"
          :matter-id="matterId"
          :source-id="analysisSource?.id ?? null"
          :analysis-busy="analysisPanel?.busy ?? false"
          :recheck-unavailable="
            selectedPdf
              ? pdfAnalysisHint
              : (analysisPanel?.recheckBlockedReason ?? '分析入口正在准备，请稍后重试。')
          "
          :recheck="recheckRanking"
          @changed="sourceChanged"
          @close="closeRanking"
        />
      </details>
    </section>

    <section class="source-next" aria-labelledby="source-next-title">
      <span class="stage-no" aria-hidden="true">5</span>
      <div class="source-next-copy">
        <h2 id="source-next-title">审阅候选计划</h2>
        <p>如需补充个人信息，请完成重新自查后核对最新候选。确认采用后才会生成正式任务。</p>
      </div>
      <RouterLink :to="{ name: 'matter-plan', params: { matterId } }" class="secondary-link">
        进入候选计划 <AppIcon name="arrow-right" :size="15" />
      </RouterLink>
    </section>
    <ElAlert type="info" :closable="false" class="machine-notice">
      机器提取和程序检查仅表示处理状态。请结合原文及适用范围核对。
    </ElAlert>
  </div>
</template>

<style scoped>
.page-heading {
  margin-bottom: var(--space-5);
}

.source-context {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3) var(--space-5);
  margin-bottom: var(--space-10);
  padding: var(--space-4) var(--space-5);
  border: 1px solid var(--review-line);
  border-radius: var(--radius-panel);
  background: var(--page2-lavender);
  color: var(--page2-brand);
}

.context-label {
  display: block;
  margin-bottom: 4px;
  color: var(--page2-muted);
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.06em;
}

.source-context strong {
  font-size: var(--text-label);
}

.source-context p {
  max-width: 72ch;
  margin: 4px 0 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.source-intake,
.source-stage {
  display: grid;
  align-content: start;
  min-width: 0;
  gap: var(--space-4);
}

.source-intake {
  gap: var(--space-12);
  margin-top: var(--space-12);
}

.source-page > .source-stage {
  margin-top: var(--space-12);
}

.stage-head {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--page2-line);
}

.stage-no {
  display: grid;
  flex: 0 0 26px;
  width: 26px;
  height: 26px;
  place-items: center;
  border: 1px solid var(--page2-line);
  border-radius: 50%;
  background: var(--surface);
  color: var(--page2-brand);
  font-family: var(--font-mono);
  font-size: var(--text-micro);
}

.stage-head h2 {
  margin: 0;
  font-size: 1.375rem;
}

.stage-hint {
  max-width: 72ch;
  margin: 4px 0 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.source-stage :deep(.source-import),
.source-stage :deep(.analysis-panel),
.source-stage .ranking-disclosure,
.source-stage .summary-row {
  margin: 0;
}

.source-stage .summary-row {
  gap: var(--space-2) var(--space-4);
}

.source-options {
  display: grid;
  gap: var(--space-2);
  margin-block-start: var(--space-3);
}

.source-options .source-card {
  flex-flow: row wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-1) var(--space-4);
  margin: 0;
  padding: var(--space-3) var(--space-4);
}

.source-card .source-name {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: var(--space-1) var(--space-2);
}

.source-name strong {
  color: var(--page2-ink);
}

.source-detail .version-bar {
  margin-block: var(--space-3);
}

.source-metadata,
.snapshot-technical {
  border-top: 1px solid var(--page2-line);
}

.source-detail summary,
.source-stage :deep(.source-import > summary) {
  min-height: 44px;
  padding-block: var(--space-3);
  font-weight: 600;
}

.source-stage :deep(.source-import:not([open])) {
  padding-block: var(--space-1);
}

.source-next {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3) var(--space-4);
  margin-top: var(--space-12);
  padding: var(--space-5) var(--space-6);
  border: 1px solid var(--review-line);
  border-radius: var(--radius-panel);
  background: var(--page2-lavender);
}

.source-next-copy {
  flex: 1 1 260px;
  min-width: 0;
}

.source-next h2 {
  margin: 0;
  color: var(--page2-brand);
  font-size: 1.25rem;
}

.source-next p {
  max-width: 70ch;
  margin: var(--space-2) 0 0;
  color: var(--page2-muted);
  font-size: var(--text-small);
}

.machine-notice {
  margin-top: var(--space-4);
}

@media (min-width: 1101px) {
  .source-page > .source-stage .source-content {
    grid-template-columns: minmax(0, 2fr) minmax(0, 1fr);
    align-items: start;
    gap: var(--space-6);
  }

  .source-page > .source-stage .source-content > :only-child {
    grid-column: 1 / -1;
  }
}
</style>
