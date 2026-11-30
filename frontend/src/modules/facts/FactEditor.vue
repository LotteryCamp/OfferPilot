<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElCheckbox, ElInput } from 'element-plus'
import type {
  Fact,
  FactCategory,
  FactWriteBody,
  ExperienceKind,
  PoliticalStatusCode,
} from './contracts'
import { experienceKinds, languageLabels, politicalStatusLabels } from './contracts'

const props = defineProps<{
  category: FactCategory
  factKey: string | null
  fact: Fact | null
}>()
const emit = defineEmits<{ save: [body: FactWriteBody]; cancel: [] }>()

const keyValue = ref('')
const title = ref('')
const scope = ref('')
const validFrom = ref('')
const rankMode = ref<'rank' | 'percentile'>('rank')
const rankPosition = ref('')
const cohortSize = ref('')
const percentile = ref('')
const gpaScore = ref('')
const count = ref('')
const languageScore = ref('')
const freeTestName = ref('')
const freeMaxScore = ref('')
const level = ref('')
const experienceKind = ref<ExperienceKind>('research')
const organization = ref('')
const role = ref('')
const startDate = ref('')
const endDate = ref('')
const ongoing = ref(false)
const hours = ref('')
const description = ref('')
const outcome = ref('')
const politicalCode = ref<PoliticalStatusCode | ''>('')
const otherType = ref<'text' | 'integer' | 'decimal' | 'boolean'>('text')
const otherText = ref('')
const otherNumber = ref('')
const otherBoolean = ref(false)
const problem = ref('')

const knownLanguageKeys = Object.keys(languageLabels)
const freeLanguage = computed(() => {
  if (props.fact) return !knownLanguageKeys.includes(props.fact.fact_key)
  if (props.factKey) return !knownLanguageKeys.includes(props.factKey)
  return languageSelection.value === '__free__'
})
const languageOptions = [
  ...knownLanguageKeys.map((key) => ({ key, label: languageLabels[key] })),
  { key: '__free__', label: '其他语言测试' },
]
const languageSelection = ref('cet4')
const keyLocked = computed(() => props.fact !== null || props.factKey !== null)

function textValue(value: unknown) {
  return typeof value === 'string' ? value : ''
}
function numberText(value: unknown) {
  return typeof value === 'number' && Number.isFinite(value) ? String(value) : ''
}
function dateText(value: unknown) {
  return typeof value === 'string' ? value : ''
}

function applyFact(fact: Fact | null) {
  problem.value = ''
  const key = fact?.fact_key ?? props.factKey ?? ''
  keyValue.value = key
  languageSelection.value = knownLanguageKeys.includes(key) ? key : '__free__'
  title.value = fact?.title ?? ''
  scope.value = fact?.scope ?? ''
  validFrom.value = fact?.valid_from ?? ''
  const value = fact?.value ?? {}
  rankMode.value = value.position === null ? 'percentile' : 'rank'
  rankPosition.value = numberText(value.position)
  cohortSize.value = numberText(value.cohort_size)
  percentile.value = numberText(value.percentile)
  gpaScore.value = numberText(value.value)
  count.value = numberText(value.count)
  languageScore.value = numberText(value.overall ?? value.score)
  freeTestName.value = textValue(value.test_name)
  freeMaxScore.value = numberText(value.max_score)
  level.value = textValue(value.level)
  experienceKind.value =
    typeof value.kind === 'string' && value.kind in experienceKinds
      ? (value.kind as ExperienceKind)
      : 'research'
  organization.value = textValue(value.organization)
  role.value = textValue(value.role)
  startDate.value = dateText(value.start_date)
  endDate.value = dateText(value.end_date)
  ongoing.value = value.ongoing === true
  hours.value = numberText(value.hours)
  description.value = textValue(value.description)
  outcome.value = textValue(value.outcome)
  politicalCode.value =
    typeof value.code === 'string' && value.code in politicalStatusLabels
      ? (value.code as PoliticalStatusCode)
      : ''
  const other = value.value
  otherType.value =
    typeof other === 'boolean'
      ? 'boolean'
      : typeof other === 'number'
        ? Number.isInteger(other)
          ? 'integer'
          : 'decimal'
        : 'text'
  otherBoolean.value = other === true
  otherText.value = typeof other === 'string' ? other : ''
  otherNumber.value = typeof other === 'number' ? String(other) : ''
}
watch(() => props.fact, applyFact, { immediate: true })
watch(languageSelection, (selection) => {
  if (selection !== '__free__') keyValue.value = selection
  else if (knownLanguageKeys.includes(keyValue.value)) keyValue.value = ''
})

function positiveInteger(raw: string, label: string) {
  if (!/^\d+$/.test(raw.trim())) throw new Error(`${label}必须是正整数`)
  const value = Number(raw)
  if (!Number.isSafeInteger(value) || value <= 0) throw new Error(`${label}必须是正整数`)
  return value
}
function nonNegativeInteger(raw: string, label: string) {
  if (!/^\d+$/.test(raw.trim())) throw new Error(`${label}必须是非负整数`)
  const value = Number(raw)
  if (!Number.isSafeInteger(value) || value < 0) throw new Error(`${label}必须是非负整数`)
  return value
}
function numberInRange(raw: string, label: string, minimum: number, maximum: number) {
  if (raw.trim() === '') throw new Error(`请填写${label}`)
  const value = Number(raw)
  if (!Number.isFinite(value) || value < minimum || value > maximum)
    throw new Error(`${label}必须在 ${minimum} 到 ${maximum} 之间`)
  return value
}
function integerInRange(raw: string, label: string, minimum: number, maximum: number) {
  const value = numberInRange(raw, label, minimum, maximum)
  if (!Number.isSafeInteger(value)) throw new Error(`${label}必须是整数`)
  return value
}
function requiredText(raw: string, label: string, maximum: number) {
  const value = raw.trim()
  if (!value) throw new Error(`请填写${label}`)
  if (value.length > maximum) throw new Error(`${label}最长 ${maximum} 字符`)
  return value
}
function optionalText(raw: string, maximum: number) {
  const value = raw.trim()
  if (!value) return null
  if (value.length > maximum) throw new Error(`该字段最长 ${maximum} 字符`)
  return value
}

function buildValue(): Record<string, unknown> {
  if (props.category === 'academic') {
    if (keyValue.value === 'gpa.rank') {
      if (rankMode.value === 'rank') {
        const position = positiveInteger(rankPosition.value, '名次')
        const cohort = positiveInteger(cohortSize.value, '参与排名总人数')
        if (position > cohort) throw new Error('名次不得大于参与排名总人数')
        return { position, cohort_size: cohort }
      }
      return { percentile: numberInRange(percentile.value, '百分位', 0.0001, 100) }
    }
    if (keyValue.value === 'gpa.score') return { value: numberInRange(gpaScore.value, 'GPA', 0, 4) }
    if (keyValue.value === 'makeup_courses')
      return { count: nonNegativeInteger(count.value, '补考课程数') }
    return { count: nonNegativeInteger(count.value, '重修课程数') }
  }
  if (props.category === 'language') {
    if (knownLanguageKeys.includes(keyValue.value)) {
      if (keyValue.value === 'ielts')
        return { overall: numberInRange(languageScore.value, 'IELTS 总分', 0, 9) }
      return {
        score: integerInRange(
          languageScore.value,
          languageLabels[keyValue.value] ?? '考试分数',
          0,
          keyValue.value === 'toefl' ? 120 : 710,
        ),
      }
    }
    return {
      test_name: requiredText(freeTestName.value, '考试名称', 60),
      score: numberInRange(languageScore.value, '分数', 0, Number.MAX_SAFE_INTEGER),
      max_score: numberInRange(freeMaxScore.value, '满分', 0.01, Number.MAX_SAFE_INTEGER),
    }
  }
  if (props.category === 'certificate' || props.category === 'competition')
    return { level: requiredText(level.value, '等级', 32) }
  if (props.category === 'experience') {
    const start = requiredText(startDate.value, '开始日期', 10)
    if (ongoing.value) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(start)) throw new Error('开始日期格式应为 YYYY-MM-DD')
      return {
        kind: experienceKind.value,
        organization: optionalText(organization.value, 120),
        role: optionalText(role.value, 120),
        start_date: start,
        end_date: null,
        ongoing: true,
        description: optionalText(description.value, 2000),
        outcome: optionalText(outcome.value, 500),
        hours: hours.value.trim() === '' ? null : numberInRange(hours.value, '时数', 0, 100000),
      }
    }
    const end = requiredText(endDate.value, '结束日期', 10)
    if (!/^\d{4}-\d{2}-\d{2}$/.test(start) || !/^\d{4}-\d{2}-\d{2}$/.test(end))
      throw new Error('日期格式应为 YYYY-MM-DD')
    if (end < start) throw new Error('结束日期不得早于开始日期')
    return {
      kind: experienceKind.value,
      organization: optionalText(organization.value, 120),
      role: optionalText(role.value, 120),
      start_date: start,
      end_date: end,
      ongoing: false,
      description: optionalText(description.value, 2000),
      outcome: optionalText(outcome.value, 500),
      hours: hours.value.trim() === '' ? null : numberInRange(hours.value, '时数', 0, 100000),
    }
  }
  if (props.category === 'political') {
    if (!politicalCode.value) throw new Error('请选择政治面貌')
    return { code: politicalCode.value }
  }
  const value =
    otherType.value === 'boolean'
      ? otherBoolean.value
      : otherType.value === 'text'
        ? requiredText(otherText.value, '值', 500)
        : otherType.value === 'integer'
          ? (() => {
              const parsed = Number(requiredText(otherNumber.value, '整数', 100))
              if (!Number.isSafeInteger(parsed)) throw new Error('值必须是整数')
              return parsed
            })()
          : numberInRange(
              otherNumber.value,
              '数值',
              -Number.MAX_SAFE_INTEGER,
              Number.MAX_SAFE_INTEGER,
            )
  return { value }
}

function buildKey(): string {
  if (props.category === 'certificate') return 'cert'
  if (props.category === 'competition') return 'comp'
  if (props.category === 'experience') return 'experience'
  if (props.category === 'political') return 'political_status'
  if (props.category === 'language' && freeLanguage.value) {
    const key = keyValue.value.trim()
    if (!/^[a-z][a-z0-9_.]{0,63}$/.test(key))
      throw new Error('新考试的事实键需以小写字母开头，只能包含小写字母、数字、下划线和点')
    return key
  }
  if (props.category === 'other') {
    const key = keyValue.value.trim()
    if (!/^[a-z][a-z0-9_.]{0,63}$/.test(key))
      throw new Error('事实键需以小写字母开头，只能包含小写字母、数字、下划线和点')
    return key
  }
  return keyValue.value
}

function submit() {
  try {
    const key = buildKey()
    const titleText = optionalText(title.value, 120)
    if (
      (props.category === 'certificate' ||
        props.category === 'competition' ||
        props.category === 'experience') &&
      !titleText
    )
      throw new Error('该类别需要填写名称')
    emit('save', {
      category: props.category,
      fact_key: key,
      title: props.category === 'academic' || props.category === 'political' ? null : titleText,
      value: buildValue(),
      scope: optionalText(scope.value, 200),
      valid_from: validFrom.value || null,
    })
  } catch (cause) {
    problem.value = cause instanceof Error ? cause.message : '请检查填写内容'
  }
}
</script>

<template>
  <form class="fact-editor" novalidate @submit.prevent="submit">
    <div v-if="category === 'language' && !keyLocked" class="fact-field">
      <label>考试</label>
      <select v-model="languageSelection" class="native-select">
        <option v-for="option in languageOptions" :key="option.key" :value="option.key">
          {{ option.label }}
        </option>
      </select>
    </div>
    <div v-if="freeLanguage || category === 'other'" class="fact-field">
      <label for="fact-key">事实键</label>
      <ElInput
        id="fact-key"
        v-model="keyValue"
        :disabled="keyLocked"
        maxlength="64"
        placeholder="小写字母开头，如 gaokao_score"
      />
    </div>

    <template v-if="category === 'academic'">
      <template v-if="keyValue === 'gpa.rank'">
        <div class="fact-field">
          <label>填写方式</label>
          <label class="inline-choice"
            ><input v-model="rankMode" type="radio" value="rank" /> 名次与总人数</label
          >
          <label class="inline-choice"
            ><input v-model="rankMode" type="radio" value="percentile" /> 百分位</label
          >
        </div>
        <template v-if="rankMode === 'rank'">
          <div class="fact-field">
            <label for="rank-position">本人排名</label>
            <ElInput id="rank-position" v-model="rankPosition" inputmode="numeric" />
          </div>
          <div class="fact-field">
            <label for="rank-cohort">参与排名总人数</label>
            <ElInput id="rank-cohort" v-model="cohortSize" inputmode="numeric" />
          </div>
        </template>
        <div v-else class="fact-field">
          <label for="rank-percentile">百分位（大于 0，不超过 100）</label>
          <ElInput id="rank-percentile" v-model="percentile" inputmode="decimal" />
        </div>
      </template>
      <div v-else-if="keyValue === 'gpa.score'" class="fact-field">
        <label for="gpa-score">GPA（0 到 4.0）</label>
        <ElInput id="gpa-score" v-model="gpaScore" inputmode="decimal" />
      </div>
      <div v-else class="fact-field">
        <label for="course-count">门数</label>
        <ElInput id="course-count" v-model="count" inputmode="numeric" />
      </div>
    </template>

    <template v-else-if="category === 'language'">
      <div class="fact-field">
        <label for="fact-title">名称（选填）</label>
        <ElInput id="fact-title" v-model="title" maxlength="120" />
      </div>
      <div v-if="!freeLanguage" class="fact-field">
        <label for="language-score">{{
          keyValue === 'ielts' ? 'IELTS 总分（0 到 9）' : '分数'
        }}</label>
        <ElInput id="language-score" v-model="languageScore" inputmode="decimal" />
      </div>
      <template v-else>
        <div class="fact-field">
          <label for="test-name">考试名称</label>
          <ElInput id="test-name" v-model="freeTestName" maxlength="60" />
        </div>
        <div class="fact-field">
          <label for="test-score">分数</label>
          <ElInput id="test-score" v-model="languageScore" inputmode="decimal" />
        </div>
        <div class="fact-field">
          <label for="test-max">满分</label>
          <ElInput id="test-max" v-model="freeMaxScore" inputmode="decimal" />
        </div>
      </template>
    </template>

    <template v-else-if="category === 'certificate' || category === 'competition'">
      <div class="fact-field">
        <label for="fact-title">名称</label>
        <ElInput id="fact-title" v-model="title" maxlength="120" />
      </div>
      <div class="fact-field">
        <label for="fact-level">等级</label>
        <ElInput id="fact-level" v-model="level" maxlength="32" />
      </div>
    </template>

    <template v-else-if="category === 'experience'">
      <div class="fact-field">
        <label for="fact-title">名称</label>
        <ElInput id="fact-title" v-model="title" maxlength="120" />
      </div>
      <div class="fact-field">
        <label for="experience-kind">类型</label>
        <select id="experience-kind" v-model="experienceKind" class="native-select">
          <option v-for="(label, value) in experienceKinds" :key="value" :value="value">
            {{ label }}
          </option>
        </select>
      </div>
      <div class="fact-field">
        <label for="experience-organization">单位（选填）</label>
        <ElInput id="experience-organization" v-model="organization" maxlength="120" />
      </div>
      <div class="fact-field">
        <label for="experience-role">角色（选填）</label>
        <ElInput id="experience-role" v-model="role" maxlength="120" />
      </div>
      <div class="fact-field">
        <label for="experience-start">开始日期</label>
        <input id="experience-start" v-model="startDate" type="date" class="native-input" />
      </div>
      <div class="fact-field">
        <label for="experience-end">结束日期</label>
        <input
          id="experience-end"
          v-model="endDate"
          type="date"
          class="native-input"
          :disabled="ongoing"
        />
      </div>
      <label class="inline-choice"><ElCheckbox v-model="ongoing" /> 仍在进行</label>
      <div class="fact-field">
        <label for="experience-hours">时数（选填）</label>
        <ElInput id="experience-hours" v-model="hours" inputmode="decimal" />
      </div>
      <div class="fact-field">
        <label for="experience-description">说明（选填）</label>
        <ElInput
          id="experience-description"
          v-model="description"
          type="textarea"
          :rows="3"
          maxlength="2000"
        />
      </div>
      <div class="fact-field">
        <label for="experience-outcome">成果（选填）</label>
        <ElInput id="experience-outcome" v-model="outcome" maxlength="500" />
      </div>
    </template>

    <div v-else-if="category === 'political'" class="fact-field">
      <label for="political-code">政治面貌</label>
      <select id="political-code" v-model="politicalCode" class="native-select">
        <option value="" disabled>请选择</option>
        <option v-for="(label, code) in politicalStatusLabels" :key="code" :value="code">
          {{ label }}
        </option>
      </select>
    </div>

    <template v-else>
      <div v-if="category === 'other'" class="fact-field">
        <label for="fact-title">名称（选填）</label>
        <ElInput id="fact-title" v-model="title" maxlength="120" />
      </div>
      <div class="fact-field">
        <label for="other-type">值类型</label>
        <select id="other-type" v-model="otherType" class="native-select">
          <option value="text">文本</option>
          <option value="integer">整数</option>
          <option value="decimal">小数</option>
          <option value="boolean">布尔</option>
        </select>
      </div>
      <div v-if="otherType === 'boolean'" class="fact-field">
        <label class="inline-choice"><ElCheckbox v-model="otherBoolean" /> 为真</label>
      </div>
      <div v-else-if="otherType === 'text'" class="fact-field">
        <label for="other-text">值</label>
        <ElInput id="other-text" v-model="otherText" maxlength="500" />
      </div>
      <div v-else class="fact-field">
        <label for="other-number">值</label>
        <ElInput id="other-number" v-model="otherNumber" inputmode="decimal" />
      </div>
    </template>

    <template v-if="category !== 'political'">
      <div class="fact-field">
        <label for="fact-scope">统计范围（选填）</label>
        <ElInput id="fact-scope" v-model="scope" maxlength="200" />
      </div>
      <div class="fact-field">
        <label for="fact-valid-from">生效日期（选填）</label>
        <input id="fact-valid-from" v-model="validFrom" type="date" class="native-input" />
      </div>
    </template>
    <p v-if="problem" class="error-text" role="alert">{{ problem }}</p>
    <div class="module-actions">
      <ElButton native-type="submit" type="primary" data-testid="fact-save">保存</ElButton>
      <ElButton data-testid="fact-cancel" @click="emit('cancel')">取消</ElButton>
    </div>
  </form>
</template>

<style scoped>
.fact-editor {
  display: grid;
  gap: 10px;
}
.fact-field {
  display: grid;
  gap: 4px;
}
.fact-field > label {
  font-weight: 600;
}
.inline-choice {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-right: 14px;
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
