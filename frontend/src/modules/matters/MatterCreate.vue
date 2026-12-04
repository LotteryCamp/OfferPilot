<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRouter } from 'vue-router'
import { useWorkspace } from '../../app/useWorkspace'
import { draftFromFacts } from '../facts/basic'
import { listFacts } from '../facts/api'
import { matterPath } from '../../router/paths'
import { createMatterSchema, matterScopeAttrsSchema, type MatterPurpose } from './types'
import { describeFailure } from './errors'

const router = useRouter()
const { mattersApi } = useWorkspace()
const form = reactive({
  goal: '',
  purpose: 'recommendation' as MatterPurpose,
  home_school: '',
  target_school: '',
  scope_year: '',
})
const fieldErrors = ref<Record<string, string>>({})
const factsHint = ref('')
const saving = ref(false)
const uncertain = ref(false)
const failure = ref('')
let mounted = true
let saved = false
const factsController = new AbortController()
const dirty = computed(() =>
  Boolean(form.goal || form.home_school.trim() || form.target_school.trim() || form.scope_year),
)

watch(
  () => form.purpose,
  (purpose) => {
    if (purpose !== 'recommendation') return
    form.target_school = ''
    delete fieldErrors.value.target_school
  },
)

onMounted(async () => {
  try {
    const facts = await listFacts('basic', factsController.signal)
    if (!mounted) return
    const school = draftFromFacts(facts).school.trim()
    if (school && !form.home_school.trim()) form.home_school = school
    if (!school) factsHint.value = '尚未在个人资料中填写本校，请手动填写。'
  } catch {
    if (!factsController.signal.aborted)
      factsHint.value = '暂时无法读取个人资料，请手动填写本校名称。'
  }
})

function preventClose(event: BeforeUnloadEvent) {
  if (saving.value || (dirty.value && !saved)) {
    event.preventDefault()
    event.returnValue = ''
  }
}
window.addEventListener('beforeunload', preventClose)
onBeforeUnmount(() => {
  mounted = false
  factsController.abort()
  window.removeEventListener('beforeunload', preventClose)
})
onBeforeRouteLeave(() => {
  if (saved) return true
  if (saving.value) return false
  return (
    !dirty.value ||
    window.confirm(
      uncertain.value
        ? '创建结果尚未确认。离开后请先在事项列表核对，避免重复创建。是否离开？'
        : '表单尚未保存，离开后需要重新填写。是否离开？',
    )
  )
})

function clearFieldError(field: string) {
  delete fieldErrors.value[field]
}

async function submit() {
  if (saving.value || uncertain.value) return
  failure.value = ''
  fieldErrors.value = {}
  const scopeAttrs: Record<string, unknown> = { purpose: form.purpose }
  if (form.home_school.trim()) scopeAttrs.home_school = form.home_school.trim()
  if (form.purpose === 'admission' && form.target_school.trim())
    scopeAttrs.target_school = form.target_school.trim()
  const scope = matterScopeAttrsSchema.safeParse(scopeAttrs)
  if (!scope.success) {
    for (const issue of scope.error.issues) {
      fieldErrors.value[String(issue.path[0])] = issue.message
    }
    await nextTick()
    document.getElementById(form.purpose === 'admission' ? 'target-school' : 'home-school')?.focus()
    return
  }
  const input = createMatterSchema.safeParse({
    goal: form.goal,
    type_code: 'pre_recommend',
    scope_year: form.scope_year.trim() ? Number(form.scope_year) : Number.NaN,
    scope_attrs: scope.data,
  })
  if (!input.success) {
    for (const issue of input.error.issues) {
      fieldErrors.value[String(issue.path[0])] =
        issue.path[0] === 'scope_year' ? '请填写 2020—2100 之间的整数年度' : issue.message
    }
    if (!form.goal.trim()) fieldErrors.value.goal = '请输入工作区名称'
    await nextTick()
    const focusId = fieldErrors.value.goal
      ? 'matter-goal'
      : fieldErrors.value.home_school
        ? 'home-school'
        : fieldErrors.value.target_school
          ? 'target-school'
          : 'scope-year'
    document.getElementById(focusId)?.focus()
    return
  }
  if (!mattersApi) {
    failure.value = '事项服务尚未连接，当前内容尚未保存。请保留表单，连接后再提交。'
    return
  }
  saving.value = true
  try {
    const created = await mattersApi.create(input.data)
    if (!mounted) return
    saved = true
    await router.push(matterPath(created.id))
  } catch (error) {
    if (!mounted) return
    const result = describeFailure(error, true)
    uncertain.value = result.uncertain
    failure.value = result.message
  } finally {
    if (mounted) saving.value = false
  }
}
</script>

<template>
  <section class="page create-workspace">
    <div class="page-header">
      <div>
        <h1 id="create-title">新建工作区</h1>
        <p class="muted">按顺序填写办理路径、学校与年度，创建工作区。</p>
      </div>
    </div>
    <div v-if="failure" class="create-feedback create-feedback-error" role="alert">
      <strong>{{ uncertain ? '创建结果尚未确认' : '无法创建工作区' }}</strong>
      <p>{{ failure }}</p>
    </div>
    <div v-else-if="!mattersApi" class="create-feedback" role="status">
      事项服务尚未连接。可以填写和检查表单，暂时无法保存。
    </div>
    <el-form
      class="create-form"
      label-position="top"
      :model="form"
      aria-labelledby="create-title"
      @submit.prevent="submit"
    >
      <ol class="create-steps">
        <li class="create-step">
          <span class="create-step-number" aria-hidden="true">1</span>
          <div class="create-step-body">
            <label class="create-question" for="matter-goal">这次要办什么？</label>
            <p class="create-hint">用一句话概括事项名称，之后可以修改。</p>
            <el-form-item :error="fieldErrors.goal">
              <el-input
                id="matter-goal"
                v-model="form.goal"
                maxlength="200"
                placeholder="例如：2027 年推免申请"
                aria-label="工作区名称"
                aria-required="true"
                :aria-invalid="Boolean(fieldErrors.goal)"
                :disabled="saving || uncertain"
                @input="clearFieldError('goal')"
              />
            </el-form-item>
          </div>
        </li>

        <li class="create-step">
          <span class="create-step-number" aria-hidden="true">2</span>
          <div class="create-step-body">
            <p id="type-question" class="create-question">属于哪类事项？</p>
            <p class="create-hint">当前仅支持推免事项。</p>
            <p class="create-type-value" aria-labelledby="type-question">推免</p>
          </div>
        </li>

        <li class="create-step">
          <span class="create-step-number" aria-hidden="true">3</span>
          <div class="create-step-body">
            <p id="purpose-question" class="create-question">办理哪条路径？</p>
            <p class="create-hint">
              本校推荐整理本校推免通知；外校接收整理目标学校的接收通知。一个工作区对应一个目标学校。
            </p>
            <div class="create-purpose" role="radiogroup" aria-labelledby="purpose-question">
              <label
                class="create-purpose-option"
                :data-selected="form.purpose === 'recommendation'"
              >
                <input
                  v-model="form.purpose"
                  type="radio"
                  value="recommendation"
                  :disabled="saving || uncertain"
                />
                <strong>本校推荐</strong>
                <span>查看本校推免、名额公示与夏令营通知</span>
              </label>
              <label class="create-purpose-option" :data-selected="form.purpose === 'admission'">
                <input
                  v-model="form.purpose"
                  type="radio"
                  value="admission"
                  :disabled="saving || uncertain"
                />
                <strong>外校接收</strong>
                <span>查看目标学校接收推免生、预推免与夏令营通知</span>
              </label>
            </div>

            <label class="create-subquestion" for="home-school">
              {{ form.purpose === 'admission' ? '本校名称（可选）' : '本校名称' }}
            </label>
            <p class="create-hint">
              {{
                form.purpose === 'admission'
                  ? '用于记录申请背景，可从个人资料带入。'
                  : '已从个人资料带入，可修改。'
              }}
            </p>
            <el-form-item :error="fieldErrors.home_school">
              <el-input
                id="home-school"
                v-model="form.home_school"
                maxlength="120"
                placeholder="例如：福州大学"
                aria-label="本校名称"
                :aria-required="form.purpose === 'recommendation'"
                :aria-invalid="Boolean(fieldErrors.home_school)"
                :disabled="saving || uncertain"
                @input="clearFieldError('home_school')"
              />
            </el-form-item>
            <p v-if="factsHint" class="create-hint">{{ factsHint }}</p>

            <template v-if="form.purpose === 'admission'">
              <label class="create-subquestion" for="target-school">目标学校</label>
              <p class="create-hint">填写接收推免生的外校名称。</p>
              <el-form-item :error="fieldErrors.target_school">
                <el-input
                  id="target-school"
                  v-model="form.target_school"
                  maxlength="120"
                  placeholder="例如：厦门大学"
                  aria-label="目标学校"
                  aria-required="true"
                  :aria-invalid="Boolean(fieldErrors.target_school)"
                  :disabled="saving || uncertain"
                  @input="clearFieldError('target_school')"
                />
              </el-form-item>
            </template>
          </div>
        </li>

        <li class="create-step">
          <span class="create-step-number" aria-hidden="true">4</span>
          <div class="create-step-body">
            <label class="create-question" for="scope-year">申请哪一年？</label>
            <p class="create-hint">填写 2020—2100 之间的整数年度。</p>
            <el-form-item :error="fieldErrors.scope_year">
              <el-input
                id="scope-year"
                v-model="form.scope_year"
                inputmode="numeric"
                maxlength="4"
                placeholder="例如：2027"
                aria-label="适用年度"
                aria-required="true"
                :aria-invalid="Boolean(fieldErrors.scope_year)"
                :disabled="saving || uncertain"
                @input="clearFieldError('scope_year')"
              />
            </el-form-item>
          </div>
        </li>
      </ol>
      <div class="form-actions create-actions">
        <el-button
          type="primary"
          native-type="submit"
          :loading="saving"
          :disabled="saving || uncertain"
        >
          {{ saving ? '正在保存' : '创建工作区' }}
        </el-button>
        <RouterLink class="secondary-link" to="/matters">
          {{ uncertain ? '去事项列表核对结果' : '取消' }}
        </RouterLink>
      </div>
    </el-form>
  </section>
</template>

<style scoped>
.create-steps {
  margin: 0;
  padding: 0;
  list-style: none;
}

.create-step {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr);
  gap: 0 var(--space-4);
}

.create-step + .create-step {
  margin-top: var(--space-6);
  padding-top: var(--space-5);
  border-top: 1px solid var(--page2-line);
}

.create-step-number {
  padding-top: 2px;
  color: var(--page2-muted);
  font-family: var(--font-mono);
  font-size: var(--text-small);
  line-height: 1.6;
}

.create-question {
  display: block;
  margin: 0;
  color: var(--page2-ink);
  font-family: var(--font-display);
  font-size: 1.0625rem;
  font-weight: 600;
  line-height: 1.4;
}

.create-hint {
  margin: 4px 0 var(--space-3);
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.6;
}

.create-purpose {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}

.create-purpose-option {
  display: grid;
  gap: var(--space-1);
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--review-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  cursor: pointer;
  transition:
    border-color var(--motion-fast) var(--ease-out),
    background-color var(--motion-fast) var(--ease-out);
}

.create-purpose-option[data-selected='true'] {
  border-color: var(--page2-brand);
  background: var(--page2-lavender);
}

.create-purpose-option input {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}

.create-purpose-option strong {
  color: var(--page2-ink);
  font-size: var(--text-label);
}

.create-purpose-option span {
  color: var(--page2-muted);
  font-size: var(--text-small);
  line-height: 1.5;
}

.create-purpose-option:focus-within {
  outline: 2px solid var(--page2-brand);
  outline-offset: 2px;
}

.create-subquestion {
  display: block;
  margin-top: var(--space-4);
  color: var(--page2-ink);
  font-size: var(--text-label);
  font-weight: 600;
}

.create-form :deep(.el-form-item) {
  margin-bottom: 0;
}

.create-type-value {
  display: inline-flex;
  min-height: 40px;
  align-items: center;
  margin: 0;
  padding: 8px 18px;
  border: 1px solid var(--review-line);
  border-radius: var(--radius-pill);
  background: var(--page2-lavender);
  color: var(--page2-brand);
  font-size: var(--text-label);
  font-weight: 600;
}

.create-form :deep(.is-error .el-input__wrapper) {
  box-shadow: 0 0 0 1.5px var(--danger-ink) inset;
}

.create-form :deep(.el-form-item__error) {
  position: static;
  width: 100%;
  padding-top: 6px;
  color: var(--danger-ink);
  font-size: var(--text-micro);
  line-height: 1.5;
}

.create-feedback {
  padding: var(--space-4) var(--space-5);
  border: 1px solid var(--info-line);
  border-radius: var(--radius-control);
  background: var(--info-bg);
  color: var(--info-ink);
}

.create-feedback {
  margin-bottom: var(--space-4);
}

.create-feedback p {
  margin: 4px 0 0;
  font-size: var(--text-label);
  line-height: 1.6;
}

.create-feedback-error {
  border-color: var(--danger-line);
  background: var(--danger-bg);
  color: var(--danger-ink);
}

.create-actions {
  gap: var(--space-3);
  margin-top: var(--space-6);
}

@media (max-width: 640px) {
  .create-purpose {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
