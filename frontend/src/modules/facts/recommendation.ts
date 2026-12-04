import { http } from '../../shared/http'
import { recommendationValue, type Fact, type RecommendationValue } from './contracts'

export const MAX_RECOMMENDATION_DOCUMENT_BYTES = 20 * 1024 * 1024
export const recommendationDocumentAccept = '.pdf,.docx,.png,.jpg,.jpeg,.webp'
const supportedExtensions = ['pdf', 'docx', 'png', 'jpg', 'jpeg', 'webp']

export function recommendationValueOf(fact: Fact | null): RecommendationValue | null {
  if (!fact) return null
  const parsed = recommendationValue.safeParse(fact.value)
  return parsed.success ? parsed.data : null
}

export function validateRecommendationDocument(file: File): string | null {
  if (file.size <= 0) return '电子文档内容为空'
  if (file.size > MAX_RECOMMENDATION_DOCUMENT_BYTES) return '电子文档不能超过 20 MB'
  const extension = file.name.split('.').pop()?.toLowerCase() ?? ''
  if (!supportedExtensions.includes(extension))
    return '仅支持 PDF、DOCX、PNG、JPEG 与 WebP 电子文档'
  return null
}

export function formatDocumentSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function factDocumentUrl(documentId: string, download = false): string {
  const base = (http.defaults.baseURL ?? '/api/v1').replace(/\/$/, '')
  const query = download ? '?download=true' : ''
  return `${base}/fact-documents/${encodeURIComponent(documentId)}${query}`
}
