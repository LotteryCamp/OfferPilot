<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElInput } from 'element-plus'
import {
  ageFromBirthDate,
  basicKeys,
  buildBasicOps,
  draftFromFacts,
  emptyBasicDraft,
  type BasicDraft,
  type BasicFactOp,
  type BasicKey,
} from './basic'
import { genderOptions, politicalStatuses, type Fact } from './contracts'

const props = defineProps<{
  facts: Fact[]
  submitting: boolean
  blocked: boolean
  preserveDraft: boolean
}>()
const emit = defineEmits<{ save: [ops: BasicFactOp[]] }>()

const draft = ref<BasicDraft>(emptyBasicDraft())
const problem = ref('')
const info = ref('')
const today = localDateText()

const age = computed(() => ageFromBirthDate(draft.value.birth_date))
const baseline = computed(() => draftFromFacts(props.facts))
const dirty = computed(() => JSON.stringify(draft.value) !== JSON.stringify(baseline.value))
const versions = computed(() => {
  const result: Partial<Record<BasicKey, number>> = {}
  for (const fact of props.facts) {
    if (fact.category === 'basic') result[fact.fact_key as BasicKey] = fact.version_no
  }
  return result
})

watch(
  baseline,
  (saved, previous) => {
    if (props.preserveDraft && previous) {
      for (const key of basicKeys) {
        if (draft.value[key] === previous[key]) Object.assign(draft.value, { [key]: saved[key] })
      }
    } else {
      draft.value = { ...saved }
    }
  },
  { immediate: true },
)
defineExpose({ dirty })
watch(
  draft,
  () => {
    problem.value = ''
    info.value = ''
  },
  { deep: true },
)

function localDateText(value = new Date()) {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(
    value.getDate(),
  ).padStart(2, '0')}`
}

function versionOf(key: BasicKey) {
  return versions.value[key] ?? null
}

function submit() {
  if (props.submitting || props.blocked) return
  try {
    problem.value = ''
    info.value = ''
    const ops = buildBasicOps(props.facts, draft.value)
    if (!ops.length) {
      info.value = '没有需要保存的修改。'
      return
    }
    emit('save', ops)
  } catch (cause) {
    problem.value = cause instanceof Error ? cause.message : '请检查填写内容'
  }
}
</script>

<template>
  <form class="basic-info-form" data-testid="basic-info-form" novalidate @submit.prevent="submit">
    <fieldset class="basic-grid" :disabled="submitting || blocked">
      <div class="fact-field">
        <label for="basic-name"
          >姓名
          <span class="field-state">{{
            versionOf('name') ? `v${versionOf('name')}` : '未填写'
          }}</span></label
        >
        <ElInput id="basic-name" v-model="draft.name" maxlength="60" />
      </div>
      <div class="fact-field">
        <label for="basic-gender"
          >性别
          <span class="field-state">{{
            versionOf('gender') ? `v${versionOf('gender')}` : '未填写'
          }}</span></label
        >
        <select id="basic-gender" v-model="draft.gender" class="native-select">
          <option value="">未填写</option>
          <option v-for="option in genderOptions" :key="option.code" :value="option.code">
            {{ option.label }}
          </option>
        </select>
      </div>
      <div class="fact-field">
        <label for="basic-birth-date"
          >出生日期
          <span class="field-state">{{
            versionOf('birth_date') ? `v${versionOf('birth_date')}` : '未填写'
          }}</span></label
        >
        <input
          id="basic-birth-date"
          v-model="draft.birth_date"
          type="date"
          class="native-input"
          :max="today"
        />
        <span v-if="age !== null" class="muted age-text">当前 {{ age }} 岁</span>
      </div>
      <div class="fact-field">
        <label for="basic-school"
          >院校
          <span class="field-state">{{
            versionOf('school') ? `v${versionOf('school')}` : '未填写'
          }}</span></label
        >
        <ElInput id="basic-school" v-model="draft.school" maxlength="120" />
      </div>
      <div class="fact-field">
        <label for="basic-major"
          >专业
          <span class="field-state">{{
            versionOf('major') ? `v${versionOf('major')}` : '未填写'
          }}</span></label
        >
        <ElInput id="basic-major" v-model="draft.major" maxlength="120" />
      </div>
      <div class="fact-field">
        <label for="basic-enrollment-year"
          >入学年份
          <span class="field-state">{{
            versionOf('enrollment_year') ? `v${versionOf('enrollment_year')}` : '未填写'
          }}</span></label
        >
        <ElInput id="basic-enrollment-year" v-model="draft.enrollment_year" inputmode="numeric" />
      </div>
      <div class="fact-field">
        <label for="basic-graduation-year"
          >毕业年份
          <span class="field-state">{{
            versionOf('graduation_year') ? `v${versionOf('graduation_year')}` : '未填写'
          }}</span></label
        >
        <ElInput id="basic-graduation-year" v-model="draft.graduation_year" inputmode="numeric" />
      </div>
      <div class="fact-field">
        <label for="basic-political-status"
          >政治面貌
          <span class="field-state">{{
            versionOf('political_status') ? `v${versionOf('political_status')}` : '未填写'
          }}</span></label
        >
        <select id="basic-political-status" v-model="draft.political_status" class="native-select">
          <option value="">未填写</option>
          <option v-for="status in politicalStatuses" :key="status.code" :value="status.code">
            {{ status.label }}
          </option>
        </select>
      </div>
    </fieldset>

    <p v-if="problem" class="error-text" role="alert">{{ problem }}</p>
    <p v-if="info" role="status">{{ info }}</p>
    <div class="module-actions">
      <ElButton
        native-type="submit"
        type="primary"
        data-testid="basic-save"
        :disabled="submitting || blocked"
        :loading="submitting"
        >保存基本信息</ElButton
      >
    </div>
  </form>
</template>

<style scoped>
.basic-info-form {
  display: grid;
  gap: 12px;
}
.basic-grid {
  border: 0;
  padding: 0;
  margin: 0;
  min-inline-size: 0;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}
.fact-field {
  display: grid;
  gap: 4px;
}
.fact-field > label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-weight: 600;
}
.field-state {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  font-weight: 400;
}
.age-text {
  font-size: 12px;
}
.native-select,
.native-input {
  min-height: 32px;
  padding: 4px 8px;
  border: 1px solid var(--el-border-color);
  border-radius: 4px;
  background: var(--el-fill-color-blank);
  color: inherit;
}
</style>
