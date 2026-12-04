<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import StatePanel from '../../shared/ui/StatePanel.vue'
import {
  createManualVersion,
  exportDownloadPath,
  exportVersion,
  finalizeVersion,
  getMaterial,
  getVersion,
  updateBlock,
} from './api'
import type { Material, MaterialBlock, MaterialVersionDetail } from './contracts'
import { describeMaterialFailure } from './errors'
import MaterialDraft from './MaterialDraft.vue'

const props = defineProps<{ matterId: string; materialId: string }>()
const emit = defineEmits<{ back: []; changed: [] }>()

const material = ref<Material | null>(null)
const version = ref<MaterialVersionDetail | null>(null)
const loading = ref(true)
const error = ref('')
const feedback = ref<{ kind: 'success' | 'error'; message: string } | null>(null)

const selectedVersionId = ref('')
const editingBlockId = ref<string | null>(null)
const editingText = ref('')
const busyBlockId = ref<string | null>(null)

const manualOpen = ref(false)
const draftOpen = ref(false)
const draftBusy = ref(false)
const manualBlocks = ref<Array<{ title: string; text: string }>>([{ title: '', text: '' }])
const manualSubmitting = ref(false)
const manualKey = ref('')

const finalizeAuthors = ref('')
const finalizeContributors = ref('')
const contributionConfirmed = ref(false)
const finalizeSubmitting = ref(false)
const finalizeKey = ref('')

const exportSubmitting = ref(false)
const exportKey = ref('')
const exportResult = ref<{ filename: string; path: string } | null>(null)

let versionSeq = 0

const statusLabels = { draft: '草稿', final: '已定稿', frozen: '已冻结' } as const
const decisionLabels = {
  pending: '待处理',
  accepted: '已接受',
  rejected: '已拒绝',
  edited: '已编辑',
} as const

const versions = computed(() => material.value?.versions ?? [])
const canEdit = computed(() => version.value?.status === 'draft')

// 表单输入变化时作废幂等键，避免把改动后的输入重放到旧操作。
watch(
  manualBlocks,
  () => {
    manualKey.value = ''
  },
  { deep: true },
)
watch([finalizeAuthors, finalizeContributors, contributionConfirmed], () => {
  finalizeKey.value = ''
})

async function load() {
  loading.value = true
  error.value = ''
  const seq = ++versionSeq
  try {
    const loaded = await getMaterial(props.materialId, new AbortController().signal)
    if (seq !== versionSeq) return
    material.value = loaded
    const target = loaded.current_version?.version_id ?? loaded.versions[0]?.version_id ?? ''
    if (!target) {
      version.value = null
      selectedVersionId.value = ''
      return
    }
    if (!loaded.versions.some((entry) => entry.version_id === selectedVersionId.value)) {
      selectedVersionId.value = target
    }
    const loadedVersion = await getVersion(selectedVersionId.value, new AbortController().signal)
    if (seq !== versionSeq) return
    version.value = loadedVersion
  } catch (cause) {
    if (seq !== versionSeq) return
    error.value = describeMaterialFailure(cause)
  } finally {
    if (seq === versionSeq) loading.value = false
  }
}

async function selectVersion(versionId: string) {
  selectedVersionId.value = versionId
  error.value = ''
  exportResult.value = null
  const seq = ++versionSeq
  try {
    const loadedVersion = await getVersion(versionId, new AbortController().signal)
    if (seq !== versionSeq) return
    version.value = loadedVersion
  } catch (cause) {
    if (seq !== versionSeq) return
    error.value = describeMaterialFailure(cause)
  }
}

function startEdit(block: MaterialBlock) {
  editingBlockId.value = block.block_id
  editingText.value = block.text
}

function cancelEdit() {
  editingBlockId.value = null
  editingText.value = ''
}

async function saveText(block: MaterialBlock) {
  const text = editingText.value
  busyBlockId.value = block.block_id
  feedback.value = null
  try {
    await updateBlock(
      version.value!.version_id,
      block.block_id,
      { text },
      new AbortController().signal,
    )
    editingBlockId.value = null
    await load()
    emit('changed')
  } catch (cause) {
    feedback.value = { kind: 'error', message: describeMaterialFailure(cause) }
  } finally {
    busyBlockId.value = null
  }
}

async function decide(block: MaterialBlock, decision: 'accepted' | 'rejected' | 'pending') {
  busyBlockId.value = block.block_id
  feedback.value = null
  try {
    await updateBlock(
      version.value!.version_id,
      block.block_id,
      { decision },
      new AbortController().signal,
    )
    await load()
    emit('changed')
  } catch (cause) {
    feedback.value = { kind: 'error', message: describeMaterialFailure(cause) }
  } finally {
    busyBlockId.value = null
  }
}

function addManualBlock() {
  manualBlocks.value.push({ title: '', text: '' })
}

function removeManualBlock(index: number) {
  manualBlocks.value.splice(index, 1)
}

async function submitManualVersion() {
  const blocks = manualBlocks.value
    .map((block) => ({ title: block.title.trim() || undefined, text: block.text }))
    .filter((block) => block.text.trim())
  if (!blocks.length) {
    feedback.value = { kind: 'error', message: '请至少填写一个区块的正文。' }
    return
  }
  manualSubmitting.value = true
  feedback.value = null
  manualKey.value = manualKey.value || crypto.randomUUID()
  try {
    const result = await createManualVersion(
      props.materialId,
      { blocks },
      manualKey.value,
      new AbortController().signal,
    )
    selectedVersionId.value = result.version.version_id
    manualOpen.value = false
    manualBlocks.value = [{ title: '', text: '' }]
    manualKey.value = ''
    await load()
    emit('changed')
  } catch (cause) {
    feedback.value = { kind: 'error', message: describeMaterialFailure(cause) }
  } finally {
    manualSubmitting.value = false
  }
}

async function submitFinalize() {
  if (!contributionConfirmed.value) {
    feedback.value = { kind: 'error', message: '请先确认作者与贡献信息。' }
    return
  }
  finalizeSubmitting.value = true
  feedback.value = null
  finalizeKey.value = finalizeKey.value || crypto.randomUUID()
  try {
    await finalizeVersion(
      version.value!.version_id,
      {
        authors: finalizeAuthors.value.trim() || undefined,
        contributors: finalizeContributors.value.trim() || undefined,
        contribution_confirmed: true,
      },
      finalizeKey.value,
      new AbortController().signal,
    )
    finalizeKey.value = ''
    await load()
    emit('changed')
  } catch (cause) {
    feedback.value = { kind: 'error', message: describeMaterialFailure(cause) }
  } finally {
    finalizeSubmitting.value = false
  }
}

async function submitExport() {
  if (!version.value) return
  exportSubmitting.value = true
  feedback.value = null
  exportKey.value = exportKey.value || crypto.randomUUID()
  try {
    const result = await exportVersion(
      version.value.version_id,
      exportKey.value,
      new AbortController().signal,
    )
    exportResult.value = {
      filename: result.export.filename,
      path: exportDownloadPath(result.export.export_id),
    }
    exportKey.value = ''
  } catch (cause) {
    feedback.value = { kind: 'error', message: describeMaterialFailure(cause) }
  } finally {
    exportSubmitting.value = false
  }
}

async function onDraftCreated() {
  draftOpen.value = false
  selectedVersionId.value = ''
  await load()
  emit('changed')
}

onMounted(load)
</script>

<template>
  <div class="material-detail">
    <div class="detail-heading">
      <button type="button" class="back-link" @click="emit('back')">← 返回材料列表</button>
      <div v-if="material" class="detail-title">
        <h2>{{ material.material_type }}</h2>
        <p v-if="material.requirement" class="muted">
          {{ material.requirement.label }} · {{ material.requirement.obligation_nature }}
        </p>
      </div>
      <el-button v-if="material" :disabled="manualSubmitting" @click="manualOpen = !manualOpen">
        新建手工版本
      </el-button>
      <el-button v-if="material" :disabled="draftBusy" @click="draftOpen = !draftOpen">
        模型草拟
      </el-button>
    </div>

    <StatePanel v-if="loading" kind="loading" title="正在读取材料" />
    <StatePanel
      v-else-if="error && !material"
      kind="error"
      title="无法读取材料"
      :description="error"
      retry
      @retry="load"
    />
    <template v-else-if="material">
      <p v-if="feedback" class="detail-feedback" :class="feedback.kind" role="status">
        {{ feedback.message }}
      </p>

      <StatePanel
        v-if="error"
        kind="error"
        title="无法读取版本"
        :description="error"
        retry
        @retry="load"
      />

      <template v-else>
        <section v-if="versions.length" class="card version-panel" aria-label="版本历史">
          <h3>版本</h3>
          <div class="version-list" role="list">
            <button
              v-for="entry in versions"
              :key="entry.version_id"
              type="button"
              class="version-item"
              :class="{ active: entry.version_id === selectedVersionId }"
              :aria-pressed="entry.version_id === selectedVersionId"
              @click="selectVersion(entry.version_id)"
            >
              <span>v{{ entry.version_no }}</span>
              <span class="version-status">{{ statusLabels[entry.status] }}</span>
              <span v-if="entry.is_current" class="version-current">当前</span>
            </button>
          </div>
        </section>

        <section v-if="version" class="card blocks-panel" aria-label="版本区块">
          <div class="blocks-heading">
            <h3>
              版本 v{{ version.version_no }}
              <span class="version-status">{{ statusLabels[version.status] }}</span>
            </h3>
            <el-button
              v-if="canEdit"
              type="primary"
              :disabled="!contributionConfirmed || finalizeSubmitting"
              :loading="finalizeSubmitting"
              @click="submitFinalize"
            >
              定稿
            </el-button>
          </div>

          <div v-if="version.missing_fact_keys.length" class="inline-note" role="status">
            待补事实：{{ version.missing_fact_keys.join('、') }}
          </div>
          <div v-if="version.stale_facts.length" class="inline-note" role="status">
            依据事实已变化，请重新核对。
          </div>

          <article v-for="block in version.blocks" :key="block.block_id" class="block-item">
            <h4 v-if="block.title">{{ block.title }}</h4>
            <template v-if="editingBlockId === block.block_id">
              <el-input v-model="editingText" type="textarea" :rows="4" :maxlength="20000" />
              <div class="block-edit-actions">
                <el-button
                  size="small"
                  :loading="busyBlockId === block.block_id"
                  @click="saveText(block)"
                >
                  保存
                </el-button>
                <el-button
                  size="small"
                  :disabled="busyBlockId === block.block_id"
                  @click="cancelEdit"
                >
                  取消
                </el-button>
              </div>
            </template>
            <template v-else>
              <p class="block-text">{{ block.text }}</p>
              <template v-if="block.suggestion">
                <div class="block-suggestion">
                  <p class="muted">建议：{{ block.suggestion.candidate_text }}</p>
                  <p class="muted">理由：{{ block.suggestion.reason }}</p>
                  <p v-if="block.suggestion.fact_refs.length" class="block-fact-refs muted">
                    建议依据：{{
                      block.suggestion.fact_refs
                        .map((ref) => `${ref.fact_key} v${ref.version_no}`)
                        .join('、')
                    }}
                  </p>
                </div>
                <p class="block-decision">
                  决定：{{ decisionLabels[block.decision ?? 'pending'] }}
                </p>
                <div v-if="canEdit" class="block-actions">
                  <el-button
                    v-if="block.decision === 'pending'"
                    size="small"
                    type="primary"
                    :loading="busyBlockId === block.block_id"
                    @click="decide(block, 'accepted')"
                  >
                    接受
                  </el-button>
                  <el-button
                    v-if="block.decision === 'pending'"
                    size="small"
                    :loading="busyBlockId === block.block_id"
                    @click="decide(block, 'rejected')"
                  >
                    拒绝
                  </el-button>
                  <el-button
                    v-if="block.decision !== 'pending' && block.decision !== null"
                    size="small"
                    :loading="busyBlockId === block.block_id"
                    @click="decide(block, 'pending')"
                  >
                    撤销决定
                  </el-button>
                  <el-button
                    size="small"
                    :loading="busyBlockId === block.block_id"
                    @click="startEdit(block)"
                  >
                    编辑
                  </el-button>
                </div>
              </template>
              <p v-else-if="block.fact_refs.length" class="block-fact-refs muted">
                依据事实：{{
                  block.fact_refs.map((ref) => `${ref.fact_key} v${ref.version_no}`).join('、')
                }}
              </p>
              <div v-if="!block.suggestion && canEdit" class="block-actions">
                <el-button
                  size="small"
                  :loading="busyBlockId === block.block_id"
                  @click="startEdit(block)"
                >
                  编辑
                </el-button>
              </div>
            </template>
          </article>

          <p v-if="!version.blocks.length" class="muted">此版本暂无区块。</p>
        </section>

        <p v-else class="muted">此材料暂无版本，可先创建手工版本。</p>

        <section v-if="manualOpen" class="card manual-panel" aria-label="新建手工版本">
          <h3>新建手工版本</h3>
          <p class="muted">手工版本不调用模型，逐块填写标题与正文即可。</p>
          <div v-for="(block, index) in manualBlocks" :key="index" class="manual-block">
            <el-input
              v-model="block.title"
              placeholder="区块标题（可选）"
              maxlength="120"
              :disabled="manualSubmitting"
            />
            <el-input
              v-model="block.text"
              type="textarea"
              :rows="3"
              placeholder="区块正文"
              maxlength="20000"
              :disabled="manualSubmitting"
            />
            <el-button
              size="small"
              :disabled="manualBlocks.length <= 1 || manualSubmitting"
              @click="removeManualBlock(index)"
            >
              删除此块
            </el-button>
          </div>
          <el-button size="small" :disabled="manualSubmitting" @click="addManualBlock">
            添加区块
          </el-button>
          <div class="panel-actions">
            <el-button type="primary" :loading="manualSubmitting" @click="submitManualVersion">
              保存手工版本
            </el-button>
            <el-button :disabled="manualSubmitting" @click="manualOpen = false">取消</el-button>
          </div>
        </section>

        <MaterialDraft
          v-if="draftOpen"
          :matter-id="matterId"
          :material-id="materialId"
          :current-version="version"
          @created="onDraftCreated"
          @close="draftOpen = false"
          @busy="draftBusy = $event"
          @refresh="load"
        />

        <section v-if="version" class="card export-panel" aria-label="导出">
          <h3>导出 DOCX</h3>
          <div class="export-form">
            <template v-if="canEdit">
              <label class="finalize-check">
                <input v-model="contributionConfirmed" type="checkbox" /> 本人确认作者与贡献信息
              </label>
              <el-input
                v-model="finalizeAuthors"
                placeholder="作者（可选，默认使用显示名）"
                maxlength="200"
              />
              <el-input
                v-model="finalizeContributors"
                placeholder="贡献者（可选）"
                maxlength="500"
              />
            </template>
            <p v-else class="muted">版本已定稿或冻结，可直接导出。</p>
            <div class="panel-actions">
              <el-button type="primary" :loading="exportSubmitting" @click="submitExport">
                导出 DOCX
              </el-button>
              <a
                v-if="exportResult"
                class="button-link export-link"
                :href="exportResult.path"
                :download="exportResult.filename"
              >
                下载 {{ exportResult.filename }}
              </a>
            </div>
          </div>
        </section>
      </template>
    </template>
  </div>
</template>

<style scoped>
.material-detail {
  display: grid;
  gap: var(--space-4);
}

.detail-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-4);
}

.detail-title {
  flex: 1 1 auto;
  min-width: 0;
}

.detail-title h2 {
  margin: 0;
}

.detail-title p {
  margin: 0;
}

.back-link {
  padding: 0;
  border: 0;
  background: none;
  color: var(--page2-brand);
  cursor: pointer;
  font: inherit;
}

.detail-feedback {
  margin: 0;
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-control);
  font-size: var(--text-label);
}

.detail-feedback.success {
  background: var(--success-bg);
  color: var(--success-ink);
}

.detail-feedback.error {
  background: var(--danger-bg);
  color: var(--danger-ink);
}

.version-panel,
.blocks-panel,
.manual-panel,
.export-panel {
  display: grid;
  gap: var(--space-3);
}

.version-list {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.version-item {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: var(--page2-ink);
  cursor: pointer;
  font: inherit;
}

.version-item.active {
  border-color: var(--page2-brand);
  color: var(--page2-brand);
  font-weight: 600;
}

.version-status {
  font-size: var(--text-small);
  color: var(--page2-muted);
}

.version-current {
  padding: 0 var(--space-1);
  border-radius: var(--radius-control);
  background: var(--page2-lavender);
  color: var(--page2-brand);
  font-size: var(--text-small);
}

.blocks-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

.blocks-heading h3 {
  margin: 0;
}

.blocks-actions,
.panel-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.block-item {
  padding: var(--space-4);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-panel);
}

.block-item h4 {
  margin: 0 0 var(--space-2);
}

.block-text {
  margin: 0 0 var(--space-3);
  white-space: pre-wrap;
}

.block-fact-refs {
  margin: 0 0 var(--space-2);
  font-size: var(--text-small);
}

.block-suggestion {
  padding: var(--space-3);
  border-radius: var(--radius-control);
  background: var(--page2-lavender);
}

.block-suggestion p {
  margin: 0 0 var(--space-1);
}

.block-decision {
  margin: var(--space-2) 0;
  font-size: var(--text-small);
  color: var(--page2-muted);
}

.block-actions,
.block-edit-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-3);
}

.manual-block {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-3);
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
}

.export-form {
  display: grid;
  gap: var(--space-3);
}

.finalize-check {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-label);
}

.export-link {
  align-self: flex-start;
}
</style>
