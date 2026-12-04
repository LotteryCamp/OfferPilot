import { z } from 'zod'

const id = z.uuid()
const positiveInteger = z.number().int().positive().max(Number.MAX_SAFE_INTEGER)

export const factCategories = [
  'basic',
  'academic',
  'language',
  'certificate',
  'competition',
  'experience',
  'recommendation',
  'other',
] as const
export type FactCategory = (typeof factCategories)[number]

export const factNavCategories = [
  'basic',
  'academic',
  'language',
  'certificate',
  'competition',
  'experience',
  'recommendation',
  'other',
] as const

export const categoryLabels: Record<FactCategory, string> = {
  basic: '基本信息',
  academic: '学业表现',
  language: '语言测试',
  certificate: '证书',
  competition: '竞赛',
  experience: '个人经历',
  recommendation: '推荐信',
  other: '其他',
}

export const genderOptions = [
  { code: 'male', label: '男' },
  { code: 'female', label: '女' },
] as const
export type GenderCode = (typeof genderOptions)[number]['code']

export const politicalStatuses = [
  { code: '01', label: '中共党员' },
  { code: '02', label: '中共预备党员' },
  { code: '03', label: '共青团员' },
  { code: '04', label: '民革会员' },
  { code: '05', label: '民盟盟员' },
  { code: '06', label: '民建会员' },
  { code: '07', label: '民进会员' },
  { code: '08', label: '农工党党员' },
  { code: '09', label: '致公党党员' },
  { code: '10', label: '九三学社社员' },
  { code: '11', label: '台盟盟员' },
  { code: '12', label: '无党派人士' },
  { code: '13', label: '群众' },
] as const

export type PoliticalStatusCode = (typeof politicalStatuses)[number]['code']

export const experienceKinds = {
  research: '科研',
  internship: '实习',
  volunteer: '志愿服务',
  club: '社团',
  student_work: '学生工作',
  other: '其他经历',
} as const
export type ExperienceKind = keyof typeof experienceKinds

export const basicLabels: Record<string, string> = {
  name: '姓名',
  gender: '性别',
  birth_date: '出生日期',
  school: '院校',
  major: '专业',
  enrollment_year: '入学年份',
  graduation_year: '毕业年份',
  political_status: '政治面貌',
}

export const academicLabels: Record<string, string> = {
  'gpa.score': 'GPA',
  'gpa.rank': 'GPA 排名',
  makeup_or_repeat_courses: '补考／重修课程数',
  non_graduation_year_credits_completed: '已修完除毕业年级外的应修学分',
}

export const languageLabels: Record<string, string> = {
  cet4: 'CET-4',
  cet6: 'CET-6',
  toefl: 'TOEFL',
  ielts: 'IELTS',
}

const registeredFactKeys = new Set([
  ...Object.keys(basicLabels),
  ...Object.keys(academicLabels),
  ...Object.keys(languageLabels),
  ...Object.keys(experienceKinds).map((kind) => `experience.${kind}`),
  'cert',
  'comp',
  'experience',
  'letters',
  'makeup_courses',
  'repeat_courses',
])

export function isCustomFactKey(factKey: string) {
  return /^[a-z][a-z0-9_.]{0,63}$/.test(factKey) && !registeredFactKeys.has(factKey)
}

export const factRecord = z.object({
  fact_id: id,
  version_id: id,
  category: z.enum(factCategories),
  fact_key: z.string().min(1),
  title: z.string().nullable(),
  value: z.record(z.string(), z.unknown()),
  value_text: z.string(),
  trust_level: z.string(),
  status: z.enum(['active', 'revoked']),
  version_status: z.enum(['draft', 'confirmed', 'superseded', 'revoked']),
  version_no: positiveInteger,
  value_hash: z.string().regex(/^[0-9a-f]{64}$/),
  confirmed_at: z.string().nullable(),
  superseded_at: z.string().nullable(),
  revoked_at: z.string().nullable(),
  created_at: z.string(),
})
export type Fact = z.infer<typeof factRecord>

export const factDocumentReference = z.object({
  document_id: id,
  filename: z.string().min(1),
  content_type: z.string().min(1),
  byte_size: positiveInteger,
  content_hash: z.string().regex(/^[0-9a-f]{64}$/),
})
export type FactDocumentReference = z.infer<typeof factDocumentReference>

export const uploadedFactDocument = factDocumentReference.extend({
  created_at: z.string(),
})
export type UploadedFactDocument = z.infer<typeof uploadedFactDocument>

export const factDocumentUploadResponse = z.object({ document: uploadedFactDocument })

export const recommendationValue = z.object({
  recommender: z.string().min(1),
  rank: z.string().nullable(),
  organization: z.string().nullable(),
  signed_date: z.string().nullable(),
  document: factDocumentReference,
})
export type RecommendationValue = z.infer<typeof recommendationValue>

export const factListResponse = z.object({ facts: z.array(factRecord) })

export const factDetailResponse = z.object({
  fact: factRecord.nullable(),
  instance: z.object({
    fact_id: id,
    category: z.enum(factCategories),
    fact_key: z.string().min(1),
    title: z.string().nullable(),
    status: z.enum(['active', 'revoked']),
    revoked_at: z.string().nullable(),
  }),
  versions: z.array(factRecord),
})
export type FactDetail = z.infer<typeof factDetailResponse>

export const factWriteResult = z.object({
  fact: factRecord.nullable(),
  created: z.boolean(),
  affected_plans: z.array(
    z.object({
      plan_id: id,
      matter_id: id,
      matter_goal: z.string(),
      version_no: positiveInteger,
      changed_fact_keys: z.array(z.string()),
    }),
  ),
  affected_matters: z.array(
    z.object({ matter_id: id, goal: z.string(), plan_count: positiveInteger }),
  ),
})
export type FactWriteResult = z.infer<typeof factWriteResult>

export interface FactWriteBody {
  category: FactCategory
  fact_key: string
  title: string | null
  value: Record<string, unknown>
}

function roundedValue(value: number, places: number) {
  const [coefficient, exponent = '0'] = String(value).split('e')
  return Math.round(Number(`${coefficient}e${Number(exponent) + places}`)) / 10 ** places
}

export function factMatchesWrite(
  fact: Pick<Fact, 'category' | 'fact_key' | 'title' | 'value'>,
  body: FactWriteBody,
) {
  if (
    fact.category !== body.category ||
    fact.fact_key !== body.fact_key ||
    fact.title !== body.title
  )
    return false
  if (body.fact_key === 'gpa.rank' && 'percentile' in body.value && fact.value.position !== null)
    return false
  if (body.category === 'recommendation') {
    const savedDocument = factDocumentReference.safeParse(fact.value.document)
    const submittedDocument = z.object({ document_id: id }).safeParse(body.value.document)
    return (
      savedDocument.success &&
      submittedDocument.success &&
      savedDocument.data.document_id === submittedDocument.data.document_id &&
      Object.entries(body.value).every(
        ([key, value]) => key === 'document' || fact.value[key] === value,
      )
    )
  }

  return Object.entries(body.value).every(([key, value]) => {
    let places: number | undefined
    if (body.category === 'academic' && body.fact_key === 'gpa.score' && key === 'value') places = 2
    if (body.category === 'academic' && body.fact_key === 'gpa.rank' && key === 'percentile')
      places = 4
    if (body.category === 'language' && body.fact_key === 'ielts' && key === 'overall') places = 1
    if (body.category === 'experience' && key === 'hours') places = 1
    return (
      fact.value[key] ===
      (typeof value === 'number' && places !== undefined ? roundedValue(value, places) : value)
    )
  })
}

export function factsForCategory(facts: Fact[], category: FactCategory) {
  return facts.filter((fact) => fact.category === category)
}

export function academicFact(facts: Fact[], factKey: string) {
  return facts.find((fact) => fact.category === 'academic' && fact.fact_key === factKey) ?? null
}

export function factLabel(fact: Pick<Fact, 'category' | 'fact_key' | 'title' | 'value'>) {
  if (fact.title) return fact.title
  if (fact.category === 'basic') return basicLabels[fact.fact_key] ?? fact.fact_key
  if (fact.category === 'academic') return academicLabels[fact.fact_key] ?? fact.fact_key
  if (fact.category === 'language') return languageLabels[fact.fact_key] ?? fact.fact_key
  if (fact.category === 'recommendation') {
    const parsed = recommendationValue.safeParse(fact.value)
    if (parsed.success) return `推荐信 · ${parsed.data.recommender}`
    return categoryLabels.recommendation
  }
  return fact.fact_key
}
