import { describe, expect, it } from 'vitest'
import {
  ageFromBirthDate,
  buildBasicOps,
  draftFromFacts,
  emptyBasicDraft,
  type BasicDraft,
} from '../../src/modules/facts/basic'
import {
  factMatchesWrite,
  isCustomFactKey,
  type Fact,
  type FactWriteBody,
} from '../../src/modules/facts/contracts'

describe('可补充的自定义事实键', () => {
  it.each(['all_required_credits', 'paper.transcript', `x${'0'.repeat(63)}`])('接受 %s', (key) => {
    expect(isCustomFactKey(key)).toBe(true)
  })
  it.each([
    '',
    '合规推荐信还缺2份',
    'Missing_Key',
    'bad key',
    'key\n',
    `x${'0'.repeat(64)}`,
    'gpa.rank',
    'makeup_or_repeat_courses',
    'non_graduation_year_credits_completed',
    'makeup_courses',
    'repeat_courses',
    'experience.research',
  ])('拒绝 %s', (key) => {
    expect(isCustomFactKey(key)).toBe(false)
  })
})

function fact(factKey: string, value: Record<string, unknown>, versionNo = 1): Fact {
  return {
    fact_id: '00000000-0000-4000-8000-000000000001',
    version_id: '00000000-0000-4000-8000-000000000002',
    category: 'basic',
    fact_key: factKey,
    title: null,
    value,
    value_text: '',
    trust_level: 'self',
    status: 'active',
    version_status: 'confirmed',
    version_no: versionNo,
    value_hash: 'a'.repeat(64),
    confirmed_at: null,
    superseded_at: null,
    revoked_at: null,
    created_at: '2026-09-09T01:00:00+00:00',
  }
}

function draft(overrides: Partial<BasicDraft> = {}): BasicDraft {
  return { ...emptyBasicDraft(), ...overrides }
}

describe('基本信息草稿', () => {
  it('从已有事实还原全部字段', () => {
    const facts = [
      fact('name', { value: '测试姓名' }),
      fact('gender', { code: 'female' }),
      fact('birth_date', { date: '2000-01-02' }),
      fact('school', { value: '福州大学' }),
      fact('major', { value: '计算机科学与技术' }),
      fact('enrollment_year', { year: 2022 }),
      fact('graduation_year', { year: 2026 }),
      fact('political_status', { code: '01' }),
    ]
    expect(draftFromFacts(facts)).toEqual({
      name: '测试姓名',
      gender: 'female',
      birth_date: '2000-01-02',
      school: '福州大学',
      major: '计算机科学与技术',
      enrollment_year: '2022',
      graduation_year: '2026',
      political_status: '01',
    })
  })

  it('按当前事实生成新增、更新、停用与跳过操作', () => {
    const facts = [
      fact('name', { value: '测试姓名' }),
      fact('gender', { code: 'male' }),
      fact('school', { value: '福州大学' }),
      fact('political_status', { code: '01' }),
    ]
    const ops = buildBasicOps(
      facts,
      draft({
        name: ' 测试姓名 ',
        gender: 'female',
        school: '',
        major: '计算机科学与技术',
        political_status: '01',
      }),
    )
    expect(ops).toEqual([
      {
        action: 'update',
        label: '性别',
        factId: '00000000-0000-4000-8000-000000000001',
        body: {
          category: 'basic',
          fact_key: 'gender',
          title: null,
          value: { code: 'female' },
        },
      },
      {
        action: 'revoke',
        label: '院校',
        factId: '00000000-0000-4000-8000-000000000001',
      },
      {
        action: 'create',
        label: '专业',
        body: {
          category: 'basic',
          fact_key: 'major',
          title: null,
          value: { value: '计算机科学与技术' },
        },
      },
    ])
  })

  it('没有变化时不生成操作', () => {
    const facts = [fact('name', { value: '测试姓名' })]
    expect(buildBasicOps(facts, draft({ name: '测试姓名' }))).toEqual([])
  })

  it('清空未保存过的字段不生成停用操作', () => {
    expect(buildBasicOps([], draft({ school: '' }))).toEqual([])
  })
})

describe('基本信息校验', () => {
  const tomorrow = (() => {
    const value = new Date()
    value.setDate(value.getDate() + 1)
    return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(
      value.getDate(),
    ).padStart(2, '0')}`
  })()

  it.each([
    ['出生日期格式', { birth_date: '2000/01/02' }, '出生日期格式应为 YYYY-MM-DD'],
    ['出生日期越界', { birth_date: '1899-12-31' }, '出生日期必须在 1900 至 2100 年之间'],
    ['出生日期无效', { birth_date: '2000-02-30' }, '出生日期无效'],
    ['出生日期晚于今天', { birth_date: tomorrow }, '出生日期不得晚于今天'],
    ['入学年份格式', { enrollment_year: '22' }, '入学年份必须是四位年份'],
    ['入学年份越界', { enrollment_year: '1899' }, '入学年份必须在 1900 到 2100 之间'],
    [
      '毕业年份早于入学年份',
      { enrollment_year: '2026', graduation_year: '2022' },
      '毕业年份不得早于入学年份',
    ],
    ['政治面貌越界', { political_status: '99' }, '政治面貌取值无效'],
  ])('拒绝%s', (_name, overrides, message) => {
    expect(() => buildBasicOps([], draft(overrides))).toThrow(message)
  })

  it('拒绝超长文本', () => {
    expect(() => buildBasicOps([], draft({ name: '姓'.repeat(61) }))).toThrow('姓名最长 60 字符')
    expect(() => buildBasicOps([], draft({ school: '校'.repeat(121) }))).toThrow(
      '院校最长 120 字符',
    )
  })
})

describe('事实写入回读核对', () => {
  it.each([
    ['academic', 'gpa.score', 'value', 3.135, 3.14],
    ['academic', 'gpa.rank', 'percentile', 3.12345, 3.1235],
    ['language', 'ielts', 'overall', 7.35, 7.4],
    ['experience', 'experience', 'hours', 0.05, 0.1],
  ] as const)('按接口精度比对 %s %s', (category, factKey, key, submitted, stored) => {
    const body: FactWriteBody = {
      category,
      fact_key: factKey,
      title: null,
      value: { [key]: submitted },
    }
    const result = { ...body, value: { position: null, [key]: stored } }
    expect(factMatchesWrite(result, body)).toBe(true)
    expect(factMatchesWrite({ ...result, value: { ...result.value, [key]: 99 } }, body)).toBe(false)
  })

  it('区分名次与百分位两种排名写法', () => {
    const body: FactWriteBody = {
      category: 'academic',
      fact_key: 'gpa.rank',
      title: null,
      value: { percentile: 10 },
    }
    expect(
      factMatchesWrite({ ...body, value: { position: 1, cohort_size: 10, percentile: 10 } }, body),
    ).toBe(false)
  })
})

describe('出生日期与年龄', () => {
  it('按生日计算周岁', () => {
    expect(ageFromBirthDate('2000-05-12', new Date(2026, 4, 11))).toBe(25)
    expect(ageFromBirthDate('2000-05-12', new Date(2026, 4, 12))).toBe(26)
  })

  it('处理闰日', () => {
    expect(ageFromBirthDate('2000-02-29', new Date(2026, 1, 28))).toBe(25)
    expect(ageFromBirthDate('2000-02-29', new Date(2026, 2, 1))).toBe(26)
  })

  it('拒绝无效或空日期', () => {
    expect(ageFromBirthDate('2000-02-30')).toBeNull()
    expect(ageFromBirthDate('')).toBeNull()
  })
})
