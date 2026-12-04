import { describe, expect, it } from 'vitest'
import { factLabel, factMatchesWrite } from './contracts'
import {
  MAX_RECOMMENDATION_DOCUMENT_BYTES,
  factDocumentUrl,
  formatDocumentSize,
  recommendationValueOf,
  validateRecommendationDocument,
} from './recommendation'

const documentId = 'e0000000-0000-4000-8000-000000000001'
const document = {
  document_id: documentId,
  filename: '推荐信.pdf',
  content_type: 'application/pdf',
  byte_size: 2048,
  content_hash: 'a'.repeat(64),
}
const value = {
  recommender: '张教授',
  rank: '教授',
  organization: '示例大学',
  signed_date: '2026-09-01',
  document,
}

function file(name: string, size = 1) {
  return new File([new Uint8Array(size)], name, { type: 'application/octet-stream' })
}

describe('推荐信电子文档校验', () => {
  it('接受 PDF、DOCX 与图片格式', () => {
    for (const name of ['letter.pdf', 'letter.docx', 'letter.png', 'letter.jpg', 'letter.jpeg']) {
      expect(validateRecommendationDocument(file(name))).toBeNull()
    }
    expect(validateRecommendationDocument(file('letter.webp'))).toBeNull()
  })

  it('拒绝不支持的扩展名与空文件', () => {
    expect(validateRecommendationDocument(file('letter.exe'))).toBe(
      '仅支持 PDF、DOCX、PNG、JPEG 与 WebP 电子文档',
    )
    expect(validateRecommendationDocument(file('letter.pdf', 0))).toBe('电子文档内容为空')
  })

  it('拒绝超过 20 MB 的电子文档', () => {
    expect(
      validateRecommendationDocument(file('letter.pdf', MAX_RECOMMENDATION_DOCUMENT_BYTES + 1)),
    ).toBe('电子文档不能超过 20 MB')
  })

  it('按大小输出可读文本', () => {
    expect(formatDocumentSize(512)).toBe('512 B')
    expect(formatDocumentSize(2048)).toBe('2.0 KB')
    expect(formatDocumentSize(3 * 1024 * 1024)).toBe('3.0 MB')
  })

  it('生成查看与下载地址', () => {
    expect(factDocumentUrl(documentId)).toBe(`/api/v1/fact-documents/${documentId}`)
    expect(factDocumentUrl(documentId, true)).toBe(
      `/api/v1/fact-documents/${documentId}?download=true`,
    )
  })
})

describe('推荐信事实展示', () => {
  it('读取推荐信值并以推荐人标识记录', () => {
    expect(recommendationValueOf({ value } as never)).toEqual(value)
    expect(factLabel({ category: 'recommendation', fact_key: 'letters', title: null, value })).toBe(
      '推荐信 · 张教授',
    )
  })

  it('缺少文档元数据时不作为推荐信值使用', () => {
    expect(recommendationValueOf({ value: { recommender: '张教授' } } as never)).toBeNull()
  })

  it('保存结果按文档标识核对推荐信事实', () => {
    const fact = {
      category: 'recommendation' as const,
      fact_key: 'letters',
      title: null,
      value,
    }
    const body = {
      category: 'recommendation' as const,
      fact_key: 'letters',
      title: null,
      value: {
        recommender: '张教授',
        rank: '教授',
        organization: '示例大学',
        signed_date: '2026-09-01',
        document: { document_id: documentId },
      },
    }
    expect(factMatchesWrite(fact, body)).toBe(true)
    expect(
      factMatchesWrite(fact, {
        ...body,
        value: { ...body.value, document: { document_id: 'e0000000-0000-4000-8000-000000000002' } },
      }),
    ).toBe(false)
    expect(
      factMatchesWrite(fact, { ...body, value: { ...body.value, recommender: '李教授' } }),
    ).toBe(false)
  })
})
