<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElCheckbox, ElInput } from 'element-plus'
import type { Fact, FactCategory, FactWriteBody, ExperienceKind } from './contracts'
import { experienceKinds, languageLabels } from './contracts'

const props = defineProps<{
  category: FactCategory
  factKey: string | null
  fact: Fact | null
  prefillTitle?: string
  requireTitle?: boolean
  blocked: boolean
  submitting: boolean
}>()
const emit = defineEmits<{ save: [body: FactWriteBody]; cancel: [] }>()

const keyValue = ref('')
const title = ref('')
const rankMode = ref<'rank' | 'percentile'>('rank')
const rankPosition = ref('')
const cohortSize = ref('')
const percentile = ref('')
const gpaScore = ref('')
const count = ref('')
const creditsCompleted = ref<boolean | null>(null)
const languageScore = ref('')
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
const otherType = ref<'text' | 'integer' | 'decimal' | 'boolean'>('text')
const otherText = ref('')
const otherNumber = ref('')
const otherBoolean = ref(false)
const problem = ref('')

const knownLanguageKeys = Object.keys(languageLabels)
const languageOptions = knownLanguageKeys.map((key) => ({
  key,
  label: languageLabels[key],
}))
const languageSelection = ref('cet4')
const keyLocked = computed(() => props.fact !== null || props.factKey !== null)
const initial = ref('')
const draft = computed(() =>
  JSON.stringify([
    keyValue.value,
    title.value,
    rankMode.value,
    rankPosition.value,
    cohortSize.value,
    percentile.value,
    gpaScore.value,
    count.value,
    creditsCompleted.value,
    languageScore.value,
    level.value,
    experienceKind.value,
    organization.value,
    role.value,
    startDate.value,
    endDate.value,
    ongoing.value,
    hours.value,
    description.value,
    outcome.value,
    otherType.value,
    otherText.value,
    otherNumber.value,
    otherBoolean.value,
  ]),
)
const dirty = computed(() => draft.value !== initial.value)
defineExpose({ dirty })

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
  languageSelection.value = knownLanguageKeys.includes(key) ? key : 'cet4'
  if (props.category === 'language' && !key) keyValue.value = languageSelection.value
  title.value = fact?.title ?? props.prefillTitle ?? ''
  const value = fact?.value ?? {}
  rankMode.value = value.position === null ? 'percentile' : 'rank'
  rankPosition.value = numberText(value.position)
  cohortSize.value = numberText(value.cohort_size)
  percentile.value = numberText(value.percentile)
  gpaScore.value = numberText(value.value)
  count.value = numberText(value.count)
  creditsCompleted.value = typeof value.value === 'boolean' ? value.value : null
  languageScore.value = numberText(value.overall ?? value.score)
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
  initial.value = draft.value
}
watch(() => props.fact, applyFact, { immediate: true })
watch(languageSelection, (selection) => {
  if (!keyLocked.value) keyValue.value = selection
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
    if (keyValue.value === 'makeup_or_repeat_courses')
      return { count: nonNegativeInteger(count.value, '补考／重修课程数') }
    if (keyValue.value === 'non_graduation_year_credits_completed') {
      if (creditsCompleted.value === null) throw new Error('请选择是或否')
      return { value: creditsCompleted.value }
    }
    throw new Error('该学业事实键不受支持')
  }
  if (props.category === 'language') {
    if (!knownLanguageKeys.includes(keyValue.value)) throw new Error('该语言测试已不再支持')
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
  if (props.category === 'certificate' || props.category === 'competition')
    return { level: requiredText(level.value, '等级', 32) }
  if (props.category === 'experience') {
    const start = requiredText(startDate.value, '开始日期', 10)
    const end = ongoing.value ? null : requiredText(endDate.value, '结束日期', 10)
    if (!/^\d{4}-\d{2}-\d{2}$/.test(start))
      throw new Error(ongoing.value ? '开始日期格式应为 YYYY-MM-DD' : '日期格式应为 YYYY-MM-DD')
    if (end !== null) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(end)) throw new Error('日期格式应为 YYYY-MM-DD')
      if (end < start) throw new Error('结束日期不得早于开始日期')
    }
    return {
      kind: experienceKind.value,
      organization: optionalText(organization.value, 120),
      role: optionalText(role.value, 120),
      start_date: start,
      end_date: end,
      ongoing: ongoing.value,
      description: optionalText(description.value, 2000),
      outcome: optionalText(outcome.value, 500),
      hours: hours.value.trim() === '' ? null : numberInRange(hours.value, '时数', 0, 100000),
    }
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
  if (props.category === 'other') {
    const key = keyValue.value.trim()
    if (!/^[a-z][a-z0-9_.]{0,63}$/.test(key))
      throw new Error('事实键需以小写字母开头，只能包含小写字母、数字、下划线和点')
    return key
  }
  return keyValue.value
}

function submit() {
  if (props.blocked || props.submitting) return
  problem.value = ''
  try {
    const key = buildKey()
    const titleText = optionalText(title.value, 120)
    if (
      (props.category === 'certificate' ||
        props.category === 'competition' ||
        props.category === 'experience' ||
        (props.category === 'other' && props.requireTitle)) &&
      !titleText
    )
      throw new Error('该类别需要填写名称')
    emit('save', {
      category: props.category,
      fact_key: key,
      title: props.category === 'academic' ? null : titleText,
      value: buildValue(),
    })
  } catch (cause) {
    problem.value = cause instanceof Error ? cause.message : '请检查填写内容'
  }
}
</script>

<template>
  <form novalidate @submit.prevent="submit">
    <fieldset class="fact-editor" :disabled="blocked || submitting">
      <div v-if="category === 'language' && !keyLocked" class="fact-field">
        <label>考试</label>
        <select v-model="languageSelection" class="native-select">
          <option v-for="option in languageOptions" :key="option.key" :value="option.key">
            {{ option.label }}
          </option>
        </select>
      </div>
      <div v-if="category === 'other' && !keyLocked" class="fact-field">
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
        <div v-else-if="keyValue === 'makeup_or_repeat_courses'" class="fact-field">
          <label for="course-count">补考／重修合计门数</label>
          <p id="course-count-hint" class="muted">将补考门数与重修门数相加；两项都没有时填 0。</p>
          <ElInput
            id="course-count"
            v-model="count"
            name="course-count"
            inputmode="numeric"
            pattern="[0-9]+"
            required
            :aria-invalid="!!problem"
            :aria-describedby="
              problem ? 'course-count-hint fact-editor-problem' : 'course-count-hint'
            "
            @input="problem = ''"
          />
        </div>
        <div
          v-else-if="keyValue === 'non_graduation_year_credits_completed'"
          class="fact-field"
          role="radiogroup"
          aria-labelledby="credits-completed-label"
          aria-required="true"
          :aria-invalid="!!problem"
          :aria-describedby="problem ? 'fact-editor-problem' : undefined"
        >
          <span id="credits-completed-label">是否已修完除毕业年级外的应修学分？</span>
          <label class="inline-choice">
            <input
              v-model="creditsCompleted"
              type="radio"
              name="credits-completed"
              :value="true"
              @change="problem = ''"
            />
            是
          </label>
          <label class="inline-choice">
            <input
              v-model="creditsCompleted"
              type="radio"
              name="credits-completed"
              :value="false"
              @change="problem = ''"
            />
            否
          </label>
        </div>
      </template>

      <template v-else-if="category === 'language'">
        <div class="fact-field">
          <label for="fact-title">名称（选填）</label>
          <ElInput id="fact-title" v-model="title" maxlength="120" />
        </div>
        <div class="fact-field">
          <label for="language-score">{{
            keyValue === 'ielts' ? 'IELTS 总分（0 到 9）' : '分数'
          }}</label>
          <ElInput id="language-score" v-model="languageScore" inputmode="decimal" />
        </div>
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

      <template v-else>
        <div v-if="category === 'other'" class="fact-field">
          <label for="fact-title">{{ requireTitle ? '名称' : '名称（选填）' }}</label>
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

      <p v-if="problem" id="fact-editor-problem" class="error-text" role="alert">{{ problem }}</p>
      <div class="module-actions">
        <ElButton native-type="submit" type="primary" data-testid="fact-save" :loading="submitting"
          >保存</ElButton
        >
        <ElButton data-testid="fact-cancel" @click="emit('cancel')">取消</ElButton>
      </div>
    </fieldset>
  </form>
</template>

<style scoped>
.fact-editor {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: var(--space-4) var(--space-5);
  min-inline-size: 0;
  margin: 0;
  padding: 0;
  border: 0;
}

.fact-field {
  display: grid;
  align-content: start;
  gap: 6px;
  min-inline-size: 0;
}

.fact-field > label,
.fact-field > span:first-child {
  color: var(--page2-ink);
  font-size: var(--text-small);
  font-weight: 500;
}

.inline-choice {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-right: var(--space-4);
  color: var(--page2-ink);
  font-size: var(--text-label);
}

.native-select,
.native-input {
  width: 100%;
  min-height: 40px;
  padding: 8px 12px;
  border: 1px solid var(--page2-line);
  border-radius: var(--radius-control);
  background: var(--surface);
  color: inherit;
  font-size: var(--text-label);
}

.native-select:focus-visible,
.native-input:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: 1px;
}

.error-text,
.module-actions {
  grid-column: 1 / -1;
}

.module-actions {
  margin-top: var(--space-1);
}
</style>
