<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref } from 'vue'
import { onBeforeRouteLeave, useRouter } from 'vue-router'
import { useWorkspace } from '../../app/useWorkspace'
import { matterPath } from '../../router/paths'
import { createMatterSchema } from './types'
import { describeFailure } from './errors'

const router = useRouter()
const { mattersApi } = useWorkspace()
const form = reactive({ goal: '', scope_year: '' })
const fieldErrors = ref<Record<string, string>>({})
const saving = ref(false)
const uncertain = ref(false)
const failure = ref('')
let mounted = true
let saved = false
const dirty = computed(() => Boolean(form.goal || form.scope_year))

function preventClose(event: BeforeUnloadEvent) {
  if (saving.value || (dirty.value && !saved)) {
    event.preventDefault()
    event.returnValue = ''
  }
}
window.addEventListener('beforeunload', preventClose)
onBeforeUnmount(() => {
  mounted = false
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
  const input = createMatterSchema.safeParse({
    goal: form.goal,
    type_code: 'pre_recommend',
    scope_year: form.scope_year.trim() ? Number(form.scope_year) : Number.NaN,
    scope_attrs: {},
  })
  if (!input.success) {
    for (const issue of input.error.issues) {
      fieldErrors.value[String(issue.path[0])] =
        issue.path[0] === 'scope_year' ? '请填写 2020—2100 之间的整数年度' : issue.message
    }
    if (!form.goal.trim()) fieldErrors.value.goal = '请输入工作区名称'
    await nextTick()
    document.getElementById(fieldErrors.value.goal ? 'matter-goal' : 'scope-year')?.focus()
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
        <p class="muted">回答三个问题，创建工作区。</p>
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
</style>
