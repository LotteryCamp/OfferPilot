<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElButton, ElEmpty, ElTag } from 'element-plus'
import BasicInfoForm from './BasicInfoForm.vue'
import FactEditor from './FactEditor.vue'
import type { BasicFactOp } from './basic'
import {
  academicFact,
  academicLabels,
  categoryLabels,
  factLabel,
  factNavCategories,
  factsForCategory,
  type Fact,
  type FactCategory,
  type FactWriteBody,
} from './contracts'
import { createFact, factsError, listFacts, revokeFact, updateFact } from './api'

const route = useRoute()
const router = useRouter()
const facts = ref<Fact[]>([])
const loading = ref(false)
const ready = ref(false)
const error = ref('')
const basicSaveError = ref('')
const basicReadRequired = ref(false)
const notice = ref('')
const category = ref<FactCategory>('basic')
const editingKey = ref<string | null>(null)
const editingFact = ref<Fact | null>(null)
const draftKey = ref<string | null>(null)
const draftTitle = ref('')
const draftRequiresTitle = ref(false)
const submitting = ref(false)
let controller: AbortController | undefined
let generation = 0

const academicKeys = ['gpa.score', 'gpa.rank', 'makeup_courses', 'repeat_courses']
const categoryFacts = computed(() => factsForCategory(facts.value, category.value))
const addLabel: Record<FactCategory, string> = {
  basic: '填写基本信息',
  academic: '新增学业表现',
  language: '新增语言测试',
  certificate: '新增证书',
  competition: '新增竞赛',
  experience: '新增经历',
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
}

function openSupplementDraft() {
  const key = typeof route.query.fact_key === 'string' ? route.query.fact_key : ''
  if (route.query.category !== 'other' || !/^[a-z][a-z0-9_.]{0,63}$/.test(key)) return
  const title = typeof route.query.title === 'string' ? route.query.title.trim() : ''
  category.value = 'other'
  editingKey.value = 'other:new'
  editingFact.value = null
  draftKey.value = key
  draftTitle.value = title.slice(0, 120)
  draftRequiresTitle.value = true
  void router.replace({ path: '/facts' })
}

onMounted(openSupplementDraft)
watch(() => route.query, openSupplementDraft)

function editAcademic(key: string) {
  editingKey.value = `academic:${key}`
  editingFact.value = academic(key)
}

function revokeAcademic(key: string) {
  const fact = academic(key)
  if (fact) void revoke(fact)
}

function editFact(fact: Fact) {
  editingKey.value = `${fact.category}:${fact.fact_id}`
  editingFact.value = fact
}

function addFact() {
  editingKey.value = `${category.value}:new`
  editingFact.value = null
}

function selectCategory(next: FactCategory) {
  category.value = next
  resetEditor()
  error.value = ''
  notice.value = ''
}

async function load() {
  const ticket = ++generation
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  error.value = ''
  try {
    const result = await listFacts(null, controller.signal)
    if (ticket !== generation) return
    facts.value = result
    ready.value = true
    basicReadRequired.value = false
  } catch (cause) {
    if (ticket !== generation) return
    error.value = factsError(cause)
  } finally {
    if (ticket === generation) loading.value = false
  }
}

async function save(body: FactWriteBody) {
  if (submitting.value) return
  const current = editingFact.value
  const ticket = generation
  const request = new AbortController()
  submitting.value = true
  error.value = ''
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
    resetEditor()
    await load()
  } catch (cause) {
    if (ticket !== generation) return
    error.value = factsError(cause)
  } finally {
    submitting.value = false
  }
}

async function saveBasic(ops: BasicFactOp[]) {
  if (submitting.value || loading.value || !ready.value || basicReadRequired.value || !ops.length)
    return
  const ticket = generation
  const request = new AbortController()
  submitting.value = true
  basicSaveError.value = ''
  error.value = ''
  notice.value = ''
  let saved = 0
  let revoked = 0
  const affectedPlans = new Set<string>()
  const affectedMatters = new Set<string>()
  try {
    for (const op of ops) {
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
    basicReadRequired.value = true
    basicSaveError.value = `${partial}保存未完成，最后一项的写入结果尚未核实。${factsError(cause)}`
  } finally {
    submitting.value = false
  }
}

async function revoke(fact: Fact) {
  if (submitting.value) return
  if (!window.confirm(`停用“${factLabel(fact)}”？停用后不再参与任何事项的个人信息自查。`)) return
  const ticket = generation
  const request = new AbortController()
  submitting.value = true
  error.value = ''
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
    error.value = factsError(cause)
  } finally {
    submitting.value = false
  }
}

void load()
onUnmounted(() => {
  generation++
  controller?.abort()
})
</script>

<template>
  <section class="page business-module facts-page" data-testid="facts-page">
    <div class="page-heading">
      <div>
        <h1>个人事实库</h1>
        <p class="muted">
          按类别维护你的个人信息。全部有效事实仅用于本人的事项自查，不会向其他用户共享。
        </p>
      </div>
      <ElButton data-testid="facts-refresh" :loading="loading" :disabled="submitting" @click="load">
        重新读取
      </ElButton>
    </div>

    <div v-if="error" role="alert" class="read-error panel">
      <p>{{ error }}</p>
      <ElButton :loading="loading" :disabled="submitting" @click="load">重试读取</ElButton>
    </div>
    <p v-if="notice" role="status" data-testid="facts-notice">{{ notice }}</p>

    <nav class="fact-tabs" aria-label="事实类别">
      <button
        v-for="item in factNavCategories"
        :key="item"
        type="button"
        :class="{ active: category === item }"
        :aria-pressed="category === item"
        @click="selectCategory(item)"
      >
        {{ categoryLabels[item] }}
      </button>
    </nav>

    <p v-if="loading && !ready" role="status">正在读取个人事实…</p>

    <section v-if="category === 'basic'" class="panel fact-section">
      <div class="section-heading">
        <h2>基本信息</h2>
        <ElTag type="info">每项保留一条有效记录</ElTag>
      </div>
      <div v-if="basicSaveError" class="read-error" role="alert">
        <p>{{ basicSaveError }}</p>
        <p v-if="basicReadRequired">请重新读取并核对已保存内容，再提交修改。</p>
        <p v-else>已重新读取，请核对表单中的当前内容。</p>
      </div>
      <BasicInfoForm
        :facts="facts"
        :submitting="submitting"
        :blocked="loading || !ready || basicReadRequired"
        @save="saveBasic"
      />
    </section>

    <section v-else-if="category === 'academic'" class="panel fact-section">
      <div class="section-heading">
        <h2>学业表现</h2>
        <ElTag type="info">每项保留一条有效记录</ElTag>
      </div>
      <article v-for="key in academicKeys" :key="key" class="fact-card">
        <template v-if="editingKey === `academic:${key}`">
          <h3>{{ academicLabels[key] }}</h3>
          <FactEditor
            :category="'academic'"
            :fact-key="key"
            :fact="editingFact"
            @save="save"
            @cancel="resetEditor"
          />
        </template>
        <template v-else>
          <div class="fact-card-heading">
            <h3>{{ academicLabels[key] }}</h3>
            <ElTag v-if="academic(key)" type="success">v{{ academic(key)?.version_no }}</ElTag>
            <ElTag v-else type="warning">未填写</ElTag>
          </div>
          <p v-if="academic(key)">
            {{ academic(key)?.value_text }}
          </p>
          <p v-else class="muted">尚未填写，参与自查前请补充。</p>
          <div class="module-actions">
            <ElButton :disabled="submitting" @click="editAcademic(key)">
              {{ academic(key) ? '更新' : '填写' }}
            </ElButton>
            <ElButton v-if="academic(key)" :disabled="submitting" @click="revokeAcademic(key)"
              >停用</ElButton
            >
          </div>
        </template>
      </article>
    </section>

    <section v-else class="panel fact-section">
      <div class="section-heading">
        <h2>{{ categoryLabels[category] }}</h2>
        <ElButton
          v-if="category !== 'other' && editingKey !== `${category}:new`"
          data-testid="fact-add"
          :disabled="submitting"
          @click="addFact"
          >{{ addLabel[category] }}</ElButton
        >
      </div>
      <div v-if="editingKey === `${category}:new`" class="fact-card">
        <h3>{{ category === 'other' ? '补充其他事实' : addLabel[category] }}</h3>
        <FactEditor
          :key="`new-${category}`"
          :category="category"
          :fact-key="draftKey"
          :fact="null"
          :prefill-title="draftTitle"
          :require-title="draftRequiresTitle"
          @save="save"
          @cancel="resetEditor"
        />
      </div>
      <ElEmpty v-if="!loading && !categoryFacts.length && editingKey !== `${category}:new`">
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
            :category="fact.category"
            :fact-key="fact.fact_key"
            :fact="fact"
            @save="save"
            @cancel="resetEditor"
          />
        </template>
        <template v-else>
          <div class="fact-card-heading">
            <h3>{{ factLabel(fact) }}</h3>
            <ElTag type="success">v{{ fact.version_no }}</ElTag>
          </div>
          <p>{{ fact.value_text }}</p>
          <div class="module-actions">
            <ElButton :disabled="submitting" @click="editFact(fact)">更新</ElButton>
            <ElButton :disabled="submitting" @click="revoke(fact)">停用</ElButton>
          </div>
        </template>
      </article>
    </section>

    <p class="muted fact-footnote">
      基本信息记录姓名、性别、出生日期、院校、专业、入学与毕业年份及政治面貌；出生日期按当天计算年龄。证书与竞赛按名称和等级匹配要求；语言测试仅支持
      CET-4、CET-6、TOEFL、IELTS。其他事实在要求自查出现未覆盖的条件时补充。个人经历可按科研、实习、志愿服务、社团与学生工作统计段数、月数和时数。
    </p>
  </section>
</template>

<style scoped>
.facts-page {
  display: grid;
  gap: 16px;
}
.fact-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.fact-tabs button {
  padding: 6px 14px;
  border: 1px solid var(--el-border-color);
  border-radius: 999px;
  background: var(--el-fill-color-blank);
  color: inherit;
  cursor: pointer;
}
.fact-tabs button.active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
  color: var(--el-color-primary);
  font-weight: 600;
}
.fact-section {
  display: grid;
  gap: 12px;
}
.fact-card {
  display: grid;
  gap: 8px;
  padding: 12px 0;
  border-top: 1px solid var(--el-border-color-lighter);
}
.fact-card:first-of-type {
  border-top: 0;
}
.fact-card h3 {
  margin: 0;
}
.fact-card-heading {
  display: flex;
  align-items: center;
  gap: 8px;
}
.fact-footnote {
  max-width: 72ch;
}
</style>
