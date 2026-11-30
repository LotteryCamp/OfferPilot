import type { Fact, FactWriteBody, GenderCode } from './contracts'
import { basicLabels, genderOptions, politicalStatuses } from './contracts'

export const basicKeys = [
  'name',
  'gender',
  'birth_date',
  'school',
  'major',
  'enrollment_year',
  'graduation_year',
  'political_status',
] as const
export type BasicKey = (typeof basicKeys)[number]

export interface BasicDraft {
  name: string
  gender: '' | GenderCode
  birth_date: string
  school: string
  major: string
  enrollment_year: string
  graduation_year: string
  political_status: string
}

export type BasicFactOp =
  | { action: 'create'; label: string; body: FactWriteBody }
  | { action: 'update'; label: string; factId: string; body: FactWriteBody }
  | { action: 'revoke'; label: string; factId: string }

export function emptyBasicDraft(): BasicDraft {
  return {
    name: '',
    gender: '',
    birth_date: '',
    school: '',
    major: '',
    enrollment_year: '',
    graduation_year: '',
    political_status: '',
  }
}

export function draftFromFacts(facts: Fact[]): BasicDraft {
  const draft = emptyBasicDraft()
  for (const fact of facts) {
    if (fact.category !== 'basic') continue
    const value = fact.value
    switch (fact.fact_key) {
      case 'name':
        draft.name = typeof value.value === 'string' ? value.value : ''
        break
      case 'gender':
        draft.gender =
          value.code === 'male' || value.code === 'female' ? (value.code as GenderCode) : ''
        break
      case 'birth_date':
        draft.birth_date = typeof value.date === 'string' ? value.date : ''
        break
      case 'school':
        draft.school = typeof value.value === 'string' ? value.value : ''
        break
      case 'major':
        draft.major = typeof value.value === 'string' ? value.value : ''
        break
      case 'enrollment_year':
        draft.enrollment_year = typeof value.year === 'number' ? String(value.year) : ''
        break
      case 'graduation_year':
        draft.graduation_year = typeof value.year === 'number' ? String(value.year) : ''
        break
      case 'political_status':
        draft.political_status = typeof value.code === 'string' ? value.code : ''
        break
    }
  }
  return draft
}

export function ageFromBirthDate(value: string, today = new Date()): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim())
  if (!match) return null
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const birth = new Date(year, month - 1, day)
  if (birth.getFullYear() !== year || birth.getMonth() !== month - 1 || birth.getDate() !== day)
    return null
  let age = today.getFullYear() - year
  const beforeBirthday =
    today.getMonth() < month - 1 || (today.getMonth() === month - 1 && today.getDate() < day)
  if (beforeBirthday) age -= 1
  return age >= 0 ? age : null
}

function textValue(raw: string, label: string, maximum: number): string | null {
  const value = raw.trim()
  if (!value) return null
  if (value.length > maximum) throw new Error(`${label}最长 ${maximum} 字符`)
  return value
}

function birthDateValue(raw: string): string | null {
  const value = raw.trim()
  if (!value) return null
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) throw new Error('出生日期格式应为 YYYY-MM-DD')
  const [year, month, day] = value.split('-').map(Number)
  if (year < 1900 || year > 2100) throw new Error('出生日期必须在 1900 至 2100 年之间')
  const parsed = new Date(year, month - 1, day)
  if (parsed.getFullYear() !== year || parsed.getMonth() !== month - 1 || parsed.getDate() !== day)
    throw new Error('出生日期无效')
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  if (parsed > today) throw new Error('出生日期不得晚于今天')
  return value
}

function yearValue(raw: string, label: string): number | null {
  const value = raw.trim()
  if (!value) return null
  if (!/^\d{4}$/.test(value)) throw new Error(`${label}必须是四位年份`)
  const year = Number(value)
  if (year < 1900 || year > 2100) throw new Error(`${label}必须在 1900 到 2100 之间`)
  return year
}

function basicFact(facts: Fact[], key: BasicKey): Fact | null {
  return facts.find((fact) => fact.category === 'basic' && fact.fact_key === key) ?? null
}

export function buildBasicOps(facts: Fact[], draft: BasicDraft): BasicFactOp[] {
  const name = textValue(draft.name, '姓名', 60)
  const school = textValue(draft.school, '院校', 120)
  const major = textValue(draft.major, '专业', 120)
  const birthDate = birthDateValue(draft.birth_date)
  const enrollmentYear = yearValue(draft.enrollment_year, '入学年份')
  const graduationYear = yearValue(draft.graduation_year, '毕业年份')
  if (enrollmentYear !== null && graduationYear !== null && graduationYear < enrollmentYear)
    throw new Error('毕业年份不得早于入学年份')

  const gender = draft.gender || null
  if (gender && !genderOptions.some((option) => option.code === gender))
    throw new Error('性别取值无效')
  const political = draft.political_status || null
  if (political && !politicalStatuses.some((status) => status.code === political))
    throw new Error('政治面貌取值无效')

  const values: Record<BasicKey, Record<string, unknown> | null> = {
    name: name === null ? null : { value: name },
    gender: gender === null ? null : { code: gender },
    birth_date: birthDate === null ? null : { date: birthDate },
    school: school === null ? null : { value: school },
    major: major === null ? null : { value: major },
    enrollment_year: enrollmentYear === null ? null : { year: enrollmentYear },
    graduation_year: graduationYear === null ? null : { year: graduationYear },
    political_status: political === null ? null : { code: political },
  }

  const ops: BasicFactOp[] = []
  for (const key of basicKeys) {
    const existing = basicFact(facts, key)
    const value = values[key]
    const label = basicLabels[key]
    if (value === null) {
      if (existing) ops.push({ action: 'revoke', label, factId: existing.fact_id })
      continue
    }
    const body: FactWriteBody = {
      category: 'basic',
      fact_key: key,
      title: null,
      value,
    }
    if (!existing) {
      ops.push({ action: 'create', label, body })
      continue
    }
    if (JSON.stringify(existing.value) !== JSON.stringify(value))
      ops.push({ action: 'update', label, factId: existing.fact_id, body })
  }
  return ops
}
