<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { ElButton, ElEmpty, ElTag } from 'element-plus'
import BasicInfoForm from './BasicInfoForm.vue'
import FactEditor from './FactEditor.vue'
import RecommendationEditor from './RecommendationEditor.vue'
import type { BasicFactOp } from './basic'
import { factDocumentUrl, formatDocumentSize, recommendationValueOf } from './recommendation'
import {
  academicFact,
  academicLabels,
  categoryLabels,
  factLabel,
  factMatchesWrite,
  factNavCategories,
  factsForCategory,
  isCustomFactKey,
  type Fact,
  type FactCategory,
  type FactWriteBody,
} from './contracts'
import {
  createFact,
  factsError,
  factWriteNeedsRead,
  getFact,
  listFacts,
  revokeFact,
  updateFact,
} from './api'

type PendingWrite =
  | { action: 'save'; body: FactWriteBody; current: Fact | null; previousIds: Set<string> }
  | { action: 'revoke'; fact: Fact }
  | { action: 'basic'; failed: BasicFactOp }

const route = useRoute()
const router = useRouter()
const facts = ref<Fact[]>([])
const loading = ref(false)
const ready = ref(false)
const readError = ref('')
const writeError = ref('')
const pendingWrite = ref<PendingWrite | null>(null)
const preserveBasicDraft = ref(false)
const retryCreate = ref<Extract<PendingWrite, { action: 'save' }> | null>(null)
const notice = ref('')
const category = ref<FactCategory>('basic')
const editingKey = ref<string | null>(null)
const editingFact = ref<Fact | null>(null)
const draftKey = ref<string | null>(null)
const draftTitle = ref('')
const draftRequiresTitle = ref(false)
const submitting = ref(false)
const basicForm = ref<InstanceType<typeof BasicInfoForm> | null>(null)
const academicEditors = ref<InstanceType<typeof FactEditor>[]>([])
const existingEditors = ref<InstanceType<typeof FactEditor>[]>([])
const newEditor = ref<InstanceType<typeof FactEditor> | null>(null)
const recommendationEditor = ref<InstanceType<typeof RecommendationEditor> | null>(null)
const historyFactId = ref<string | null>(null)
const historyVersions = ref<Fact[]>([])
const historyLoading = ref(false)
const historyError = ref('')
let historyGeneration = 0
const dirty = computed(() =>
  Boolean(
    basicForm.value?.dirty ||
    newEditor.value?.dirty ||
    recommendationEditor.value?.dirty ||
    academicEditors.value.some((editor) => editor.dirty) ||
    existingEditors.value.some((editor) => editor.dirty),
  ),
)
const guarded = computed(
  () => submitting.value || dirty.value || Boolean(pendingWrite.value || retryCreate.value),
)
const writesBlocked = computed(
  () =>
    submitting.value ||
    loading.value ||
    !ready.value ||
    Boolean(readError.value || pendingWrite.value),
)
let controller: AbortController | undefined
let generation = 0

const academicKeys = Object.keys(academicLabels)
const categoryFacts = computed(() => factsForCategory(facts.value, category.value))
const addLabel: Record<FactCategory, string> = {
  basic: '填写基本信息',
  academic: '新增学业表现',
  language: '新增语言测试',
  certificate: '新增证书',
  competition: '新增竞赛',
  experience: '新增经历',
  recommendation: '新增推荐信',
  other: '新增其他事实',
}

function academic(key: string) {
  return academicFact(facts.value, key)
}

function resetEditor() {
  editingKey.value = null
  editingFact.value = null
  draftKey.value = null
  draftTitle.value = ''
  draftRequiresTitle.value = false
  retryCreate.value = null
  historyGeneration++
  historyFactId.value = null
  historyVersions.value = []
  historyError.value = ''
  historyLoading.value = false
}

function canDiscardDraft() {
  if (submitting.value) return false
  if (pendingWrite.value || retryCreate.value)
    return window.confirm(
      '有一项写入尚未核实。离开后请先核对已保存的事实，避免重复写入。是否继续？',
    )
  return !dirty.value || window.confirm('个人事实有未保存的修改。是否放弃这些修改？')
}

function closeEditor() {
  if (!canDiscardDraft()) return
  resetEditor()
  if (!pendingWrite.value) writeError.value = ''
}

onBeforeRouteLeave(canDiscardDraft)
onBeforeRouteUpdate((to, from) => {
  if (submitting.value) return false
  if (to.path === from.path && !Object.keys(to.query).length) return true
  return canDiscardDraft()
})

function preventClose(event: BeforeUnloadEvent) {
  event.preventDefault()
  event.returnValue = ''
}
watch(guarded, (enabled) => {
  if (enabled) window.addEventListener('beforeunload', preventClose)
  else window.removeEventListener('beforeunload', preventClose)
})

function openSupplementDraft() {
  const key = typeof route.query.fact_key === 'string' ? route.query.fact_key : ''
  if (route.query.category !== 'other' || !isCustomFactKey(key)) return
  const title = typeof route.query.title === 'string' ? route.query.title.trim() : ''
  if (pendingWrite.value) return
  resetEditor()
  category.value = 'other'
  editingKey.value = 'other:new'
  draftKey.value = key
  draftTitle.value = title.slice(0, 120)
  draftRequiresTitle.value = true
  if (ready.value) useExistingSupplement(facts.value)
  void router.replace({ name: 'facts' })
}

function useExistingSupplement(latest: Fact[]) {
  if (editingKey.value !== 'other:new' || !draftKey.value) return
  const saved = latest.find((fact) => fact.category === 'other' && fact.fact_key === draftKey.value)
  if (!saved) return
  resetEditor()
  editingFact.value = saved
  editingKey.value = `other:${saved.fact_id}`
}

onMounted(openSupplementDraft)
watch(() => route.query, openSupplementDraft)

function editAcademic(key: string) {
  if (writesBlocked.value || !canDiscardDraft()) return
  resetEditor()
  writeError.value = ''
  editingKey.value = `academic:${key}`
  editingFact.value = academic(key)
}

function revokeAcademic(key: string) {
  const fact = academic(key)
  if (fact) void revoke(fact)
}

function editFact(fact: Fact) {
  if (writesBlocked.value || !canDiscardDraft()) return
  resetEditor()
  writeError.value = ''
  editingKey.value = `${fact.category}:${fact.fact_id}`
  editingFact.value = fact
}

function documentName(fact: Fact) {
  return recommendationValueOf(fact)?.document.filename ?? ''
}

function documentSize(fact: Fact) {
  const document = recommendationValueOf(fact)?.document
  return document ? formatDocumentSize(document.byte_size) : ''
}

function documentHref(fact: Fact, download = false) {
  const document = recommendationValueOf(fact)?.document
  return document ? factDocumentUrl(document.document_id, download) : ''
}

function formatTimestamp(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

async function toggleHistory(fact: Fact) {
  if (historyFactId.value === fact.fact_id) {
    historyGeneration++
    historyFactId.value = null
    historyVersions.value = []
    historyError.value = ''
    historyLoading.value = false
    return
  }
  const ticket = ++historyGeneration
  historyFactId.value = fact.fact_id
  historyVersions.value = []
  historyError.value = ''
  historyLoading.value = true
  try {
    const detail = await getFact(fact.fact_id, new AbortController().signal)
    if (ticket !== historyGeneration) return
    historyVersions.value = detail.versions
  } catch (cause) {
    if (ticket !== historyGeneration) return
    historyError.value = factsError(cause)
  } finally {
    if (ticket === historyGeneration) historyLoading.value = false
  }
}

function addFact() {
  if (writesBlocked.value || !canDiscardDraft()) return
  resetEditor()
  writeError.value = ''
  editingKey.value = `${category.value}:new`
}

function selectCategory(next: FactCategory) {
  if (next === category.value || !canDiscardDraft()) return
  category.value = next
  resetEditor()
  if (!pendingWrite.value) writeError.value = ''
  notice.value = ''
}

function reconcileWrite(write: PendingWrite, latest: Fact[]) {
  if (write.action === 'basic') {
    const failed = write.failed
    const applied =
      failed.action === 'revoke'
        ? !latest.some((fact) => fact.fact_id === failed.factId)
        : latest.some(
            (fact) =>
              (failed.action !== 'update' || fact.fact_id === failed.factId) &&
              factMatchesWrite(fact, failed.body),
          )
    if (applied) writeError.value = ''
    notice.value = applied
      ? `已读取基本信息，“${failed.label}”的当前内容符合提交。请核对其余修改后继续。`
      : `已读取基本信息，尚未看到“${failed.label}”的提交结果。请核对表单后继续。`
    return
  }
  if (write.action === 'revoke') {
    writeError.value = ''
    if (latest.some((fact) => fact.fact_id === write.fact.fact_id)) {
      notice.value = `已重新读取，“${factLabel(write.fact)}”仍处于启用状态，请核对后再操作。`
    } else {
      notice.value = `已重新读取，“${factLabel(write.fact)}”已不在有效记录中。`
      if (editingFact.value?.fact_id === write.fact.fact_id) resetEditor()
    }
    return
  }
  if (
    latest.some((fact) =>
      write.current
        ? fact.fact_id === write.current.fact_id && factMatchesWrite(fact, write.body)
        : !write.previousIds.has(fact.fact_id) && factMatchesWrite(fact, write.body),
    )
  ) {
    writeError.value = ''
    notice.value = `已重新读取，当前列表中已有与本次提交一致的“${factLabel(write.body)}”。`
    resetEditor()
    return
  }
  if (write.current) {
    const current = latest.find((fact) => fact.fact_id === write.current?.fact_id)
    if (!current || current.version_id !== write.current.version_id) {
      resetEditor()
      writeError.value = ''
      notice.value = '已重新读取，原记录已变化，请核对当前列表后再编辑。'
      return
    }
  } else {
    const { category, fact_key } = write.body
    retryCreate.value = ['basic', 'academic', 'other'].includes(category) ? null : write
    const occupied = latest.some((fact) => fact.category === category && fact.fact_key === fact_key)
    if (!retryCreate.value && occupied) {
      resetEditor()
      writeError.value = ''
      notice.value = '已重新读取，该事实键已有当前记录，请打开现有记录核对。'
      return
    }
  }
  writeError.value = '已重新读取，尚未确认本次保存结果。请先核对当前列表，避免重复写入。'
}

async function load() {
  const ticket = ++generation
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  readError.value = ''
  try {
    const result = await listFacts(null, controller.signal)
    if (ticket !== generation) return
    const pending = pendingWrite.value
    const reconcile = pending ?? retryCreate.value
    preserveBasicDraft.value = pending?.action === 'basic'
    facts.value = result
    if (!ready.value) useExistingSupplement(result)
    ready.value = true
    if (reconcile) {
      reconcileWrite(reconcile, result)
      pendingWrite.value = null
    }
  } catch (cause) {
    if (ticket !== generation) return
    readError.value = factsError(cause)
  } finally {
    if (ticket === generation) loading.value = false
  }
}

function reload() {
  if (submitting.value || loading.value) return
  if (ready.value && !pendingWrite.value && !retryCreate.value) {
    if (!canDiscardDraft()) return
    resetEditor()
    writeError.value = ''
  }
  void load()
}

async function save(body: FactWriteBody) {
  if (writesBlocked.value) return
  if (
    retryCreate.value &&
    !window.confirm('请先核对列表，确认其中没有刚才提交的事实。确定再次新增吗？')
  )
    return
  const current = editingFact.value
  const ticket = generation
  const request = new AbortController()
  const previousIds = new Set(facts.value.map((fact) => fact.fact_id))
  submitting.value = true
  writeError.value = ''
  notice.value = ''
  try {
    const result = current
      ? await updateFact(current.fact_id, body, request.signal)
      : await createFact(body, request.signal)
    if (ticket !== generation) return
    const version = result.fact ? ` v${result.fact.version_no}` : ''
    const affected = result.affected_matters.length
      ? `；${result.affected_matters.length} 个事项的 ${result.affected_plans.length} 个待审候选计划引用了旧版本，需重新分析`
      : ''
    notice.value = `已保存 ${factLabel(body)}${version}${affected}。`
    recommendationEditor.value?.commit()
    resetEditor()
    await load()
  } catch (cause) {
    if (ticket !== generation) return
    writeError.value = factsError(cause)
    if (factWriteNeedsRead(cause)) {
      pendingWrite.value = { action: 'save', body, current, previousIds }
      await load()
    }
  } finally {
    submitting.value = false
  }
}

async function saveBasic(ops: BasicFactOp[]) {
  if (writesBlocked.value || !ops.length) return
  const ticket = generation
  const request = new AbortController()
  submitting.value = true
  writeError.value = ''
  notice.value = ''
  let saved = 0
  let revoked = 0
  let failed: BasicFactOp | undefined
  const affectedPlans = new Set<string>()
  const affectedMatters = new Set<string>()
  try {
    for (const op of ops) {
      failed = op
      const result =
        op.action === 'create'
          ? await createFact(op.body, request.signal)
          : op.action === 'update'
            ? await updateFact(op.factId, op.body, request.signal)
            : await revokeFact(op.factId, request.signal)
      if (ticket !== generation) return
      if (op.action === 'revoke') revoked += 1
      else saved += 1
      for (const plan of result.affected_plans) affectedPlans.add(plan.plan_id)
      for (const matter of result.affected_matters) affectedMatters.add(matter.matter_id)
    }
    const parts: string[] = []
    if (saved) parts.push(`已保存 ${saved} 项`)
    if (revoked) parts.push(`已停用 ${revoked} 项`)
    const affected = affectedPlans.size
      ? `；${affectedMatters.size} 个事项的 ${affectedPlans.size} 个待审候选计划引用了旧版本，需重新分析`
      : ''
    notice.value = `${parts.join('，')}${affected}。`
    await load()
  } catch (cause) {
    if (ticket !== generation) return
    const done: string[] = []
    if (saved) done.push(`已保存 ${saved} 项`)
    if (revoked) done.push(`已停用 ${revoked} 项`)
    const partial = done.length ? `${done.join('，')}。` : ''
    writeError.value = `${partial}保存未完成。${factsError(cause)}`
    if (failed && (saved || revoked || factWriteNeedsRead(cause))) {
      pendingWrite.value = { action: 'basic', failed }
      await load()
    }
  } finally {
    submitting.value = false
  }
}

async function revoke(fact: Fact) {
  if (writesBlocked.value) return
  if (editingFact.value?.fact_id === fact.fact_id && !canDiscardDraft()) return
  if (!window.confirm(`停用“${factLabel(fact)}”？停用后不再参与任何事项的个人信息自查。`)) return
  const ticket = generation
  const request = new AbortController()
  submitting.value = true
  writeError.value = ''
  notice.value = ''
  try {
    const result = await revokeFact(fact.fact_id, request.signal)
    if (ticket !== generation) return
    const affected = result.affected_matters.length
      ? `；${result.affected_matters.length} 个事项的 ${result.affected_plans.length} 个待审候选计划引用了该事实，需重新分析`
      : ''
    notice.value = `已停用 ${factLabel(fact)}${affected}。`
    if (editingKey.value === `${fact.category}:${fact.fact_id}`) resetEditor()
    await load()
  } catch (cause) {
    if (ticket !== generation) return
    writeError.value = factsError(cause)
    if (factWriteNeedsRead(cause)) {
      pendingWrite.value = { action: 'revoke', fact }
      await load()
    }
  } finally {
    submitting.value = false
  }
}

void load()
onUnmounted(() => {
  generation++
  controller?.abort()
  window.removeEventListener('beforeunload', preventClose)
})
</script>

<template>
  <section class="page business-module facts-page" data-testid="facts-page">
    <div class="page-heading">
      <div>
        <h1>个人事实库</h1>
        <p class="muted">按类别维护你的个人信息。</p>
      </div>
    </div>

    <div v-if="readError" role="alert" class="read-error panel">
      <p>{{ readError }}</p>
      <p v-if="ready">下方为上次读取的记录，重新读取成功后方可操作。</p>
      <ElButton :loading="loading" :disabled="submitting" @click="reload">重试读取</ElButton>
    </div>
    <p v-if="writeError" role="alert" class="error-text">{{ writeError }}</p>
    <p v-if="pendingWrite" role="status">请重新读取核对写入结果。</p>
    <p v-if="submitting" role="status">正在保存或核对个人事实，请等待操作结束。</p>
    <p v-if="notice" role="status" data-testid="facts-notice">{{ notice }}</p>

    <div class="facts-layout">
      <nav class="fact-tabs" aria-label="事实类别">
        <button
          v-for="item in factNavCategories"
          :key="item"
          type="button"
          :class="{ active: category === item }"
          :aria-pressed="category === item"
          :disabled="submitting"
          @click="selectCategory(item)"
        >
          {{ categoryLabels[item] }}
        </button>
      </nav>

      <div class="facts-content">
        <p v-if="loading && !ready" role="status">正在读取个人事实…</p>

        <template v-if="ready">
          <section v-if="category === 'basic'" class="panel fact-section">
            <div class="section-heading">
              <h2>基本信息</h2>
            </div>
            <BasicInfoForm
              ref="basicForm"
              :facts="facts"
              :submitting="submitting"
              :blocked="writesBlocked"
              :preserve-draft="preserveBasicDraft"
              @save="saveBasic"
            />
          </section>

          <section v-else-if="category === 'academic'" class="panel fact-section">
            <div class="section-heading">
              <h2>学业表现</h2>
            </div>
            <article v-for="key in academicKeys" :key="key" class="fact-card">
              <template v-if="editingKey === `academic:${key}`">
                <h3>{{ academicLabels[key] }}</h3>
                <FactEditor
                  ref="academicEditors"
                  :category="'academic'"
                  :fact-key="key"
                  :fact="editingFact"
                  :blocked="writesBlocked"
                  :submitting="submitting"
                  @save="save"
                  @cancel="closeEditor"
                />
              </template>
              <template v-else>
                <div class="fact-card-heading">
                  <h3>{{ academicLabels[key] }}</h3>
                  <ElTag v-if="academic(key)" type="success"
                    >v{{ academic(key)?.version_no }}</ElTag
                  >
                  <ElTag v-else type="warning">未填写</ElTag>
                </div>
                <p v-if="academic(key)">
                  {{ academic(key)?.value_text }}
                </p>
                <p v-else class="muted">尚未填写，参与自查前请补充。</p>
                <div class="module-actions">
                  <ElButton :disabled="writesBlocked" @click="editAcademic(key)">
                    {{ academic(key) ? '更新' : '填写' }}
                  </ElButton>
                  <ElButton
                    v-if="academic(key)"
                    :disabled="writesBlocked"
                    @click="revokeAcademic(key)"
                    >停用</ElButton
                  >
                </div>
              </template>
            </article>
          </section>

          <section v-else-if="category === 'recommendation'" class="panel fact-section">
            <div class="section-heading">
              <h2>推荐信</h2>
              <ElButton
                v-if="editingKey !== 'recommendation:new'"
                data-testid="recommendation-add"
                :disabled="writesBlocked"
                @click="addFact"
                >新增推荐信</ElButton
              >
            </div>

            <div v-if="editingKey?.startsWith('recommendation:')" class="fact-card">
              <h3>{{ editingFact ? factLabel(editingFact) : '新增推荐信' }}</h3>
              <RecommendationEditor
                ref="recommendationEditor"
                :fact="editingFact"
                :blocked="writesBlocked"
                :submitting="submitting"
                @save="save"
                @cancel="closeEditor"
              />
            </div>

            <ElEmpty v-if="!loading && !readError && !categoryFacts.length && !editingKey">
              尚未填写推荐信
            </ElEmpty>

            <article
              v-for="fact in categoryFacts.filter(
                (item) => editingKey !== `recommendation:${item.fact_id}`,
              )"
              :key="fact.fact_id"
              class="fact-card"
              :data-fact-id="fact.fact_id"
            >
              <div class="fact-card-heading">
                <h3>{{ factLabel(fact) }}</h3>
                <ElTag type="success">v{{ fact.version_no }}</ElTag>
              </div>
              <p>{{ fact.value_text }}</p>
              <p v-if="documentHref(fact)" class="document-links">
                {{ documentName(fact) }}（{{ documentSize(fact) }}）
                <a :href="documentHref(fact)" target="_blank" rel="noopener">查看</a>
                <a :href="documentHref(fact, true)" target="_blank" rel="noopener">下载</a>
              </p>
              <div class="module-actions">
                <ElButton :disabled="writesBlocked" @click="editFact(fact)">更新</ElButton>
                <ElButton :disabled="writesBlocked" @click="revoke(fact)">停用</ElButton>
                <ElButton :disabled="writesBlocked" @click="toggleHistory(fact)">
                  {{ historyFactId === fact.fact_id ? '收起历史版本' : '历史版本' }}
                </ElButton>
              </div>
              <div v-if="historyFactId === fact.fact_id" class="fact-history">
                <p v-if="historyLoading" role="status">正在读取历史版本…</p>
                <p v-else-if="historyError" role="alert" class="error-text">
                  {{ historyError }}
                </p>
                <ul v-else>
                  <li v-for="version in historyVersions" :key="version.version_id">
                    <p>
                      第 {{ version.version_no }} 版 · {{ formatTimestamp(version.created_at) }}
                    </p>
                    <p>{{ version.value_text }}</p>
                    <p v-if="documentHref(version)" class="document-links">
                      {{ documentName(version) }}（{{ documentSize(version) }}）
                      <a :href="documentHref(version)" target="_blank" rel="noopener">查看</a>
                      <a :href="documentHref(version, true)" target="_blank" rel="noopener">下载</a>
                    </p>
                  </li>
                </ul>
              </div>
            </article>
          </section>

          <section v-else class="panel fact-section">
            <div class="section-heading">
              <h2>{{ categoryLabels[category] }}</h2>
              <ElButton
                v-if="category !== 'other' && editingKey !== `${category}:new`"
                data-testid="fact-add"
                :disabled="writesBlocked"
                @click="addFact"
                >{{ addLabel[category] }}</ElButton
              >
            </div>
            <div v-if="editingKey === `${category}:new`" class="fact-card">
              <h3>{{ category === 'other' ? '补充其他事实' : addLabel[category] }}</h3>
              <FactEditor
                ref="newEditor"
                :key="`${category}:${draftKey ?? 'new'}`"
                :category="category"
                :fact-key="draftKey"
                :fact="null"
                :prefill-title="draftTitle"
                :require-title="draftRequiresTitle"
                :blocked="writesBlocked"
                :submitting="submitting"
                @save="save"
                @cancel="closeEditor"
              />
            </div>
            <ElEmpty
              v-if="
                !loading && !readError && !categoryFacts.length && editingKey !== `${category}:new`
              "
            >
              {{
                category === 'other'
                  ? '其他事实只在要求自查出现未覆盖的条件时补充。'
                  : `尚未填写${categoryLabels[category]}`
              }}
            </ElEmpty>
            <article
              v-for="fact in categoryFacts"
              :key="fact.fact_id"
              class="fact-card"
              :data-fact-id="fact.fact_id"
            >
              <template v-if="editingKey === `${fact.category}:${fact.fact_id}`">
                <h3>{{ factLabel(fact) }}</h3>
                <FactEditor
                  ref="existingEditors"
                  :category="fact.category"
                  :fact-key="fact.fact_key"
                  :fact="editingFact"
                  :blocked="writesBlocked"
                  :submitting="submitting"
                  @save="save"
                  @cancel="closeEditor"
                />
              </template>
              <template v-else>
                <div class="fact-card-heading">
                  <h3>{{ factLabel(fact) }}</h3>
                  <ElTag type="success">v{{ fact.version_no }}</ElTag>
                </div>
                <p>{{ fact.value_text }}</p>
                <div class="module-actions">
                  <ElButton :disabled="writesBlocked" @click="editFact(fact)">更新</ElButton>
                  <ElButton :disabled="writesBlocked" @click="revoke(fact)">停用</ElButton>
                </div>
              </template>
            </article>
          </section>
        </template>
      </div>
    </div>
  </section>
</template>

<style scoped>
.facts-page {
  display: grid;
  gap: var(--space-5);
}

.facts-layout {
  display: grid;
  grid-template-columns: 180px minmax(0, 1fr);
  align-items: start;
  gap: var(--space-8);
}

.fact-tabs {
  position: sticky;
  top: 80px;
  display: grid;
  align-content: start;
  gap: 2px;
}

.fact-tabs button {
  padding: 9px 12px;
  border: 1px solid transparent;
  border-radius: var(--radius-control);
  background: transparent;
  color: var(--page2-muted);
  font-size: var(--text-label);
  text-align: left;
  cursor: pointer;
  transition:
    background-color var(--motion-fast) var(--ease-out),
    color var(--motion-fast) var(--ease-out);
}

.fact-tabs button:hover {
  background: var(--surface);
  color: var(--page2-ink);
}

.fact-tabs button.active {
  border-color: var(--review-line);
  background: var(--page2-lavender);
  color: var(--page2-brand);
  font-weight: 600;
}

.facts-content {
  min-width: 0;
}

.fact-section {
  display: grid;
  gap: var(--space-4);
}

.fact-card {
  display: grid;
  gap: var(--space-2);
  padding: var(--space-4) 0;
  border-top: 1px solid var(--page2-line);
}

.fact-card:first-of-type {
  border-top: 0;
}

.fact-card h3 {
  margin: 0;
}

.fact-card p {
  margin: 0;
}

.fact-card-heading {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.document-links {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.fact-history {
  margin-top: var(--space-2);
  padding-top: var(--space-3);
  border-top: 1px dashed var(--page2-line);
}

.fact-history ul {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding: 0;
  list-style: none;
}

.fact-history li {
  display: grid;
  gap: 4px;
}

.fact-history p {
  margin: 0;
}

@media (max-width: 860px) {
  .facts-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-4);
  }

  .fact-tabs {
    position: static;
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1);
    padding-bottom: var(--space-2);
    border-bottom: 1px solid var(--page2-line);
  }

  .fact-tabs button {
    padding: 6px 12px;
    border-color: var(--page2-line);
  }
}
</style>
