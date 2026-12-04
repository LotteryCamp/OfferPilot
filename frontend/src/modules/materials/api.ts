import { z } from 'zod'
import { http } from '../../shared/http'
import {
  materialBlockSchema,
  materialExportSchema,
  materialSchema,
  versionDetailSchema,
  versionSummarySchema,
  type CreateMaterialInput,
  type DraftVersionInput,
  type FinalizeInput,
  type ManualVersionInput,
  type UpdateBlockInput,
} from './contracts'

const materialResponse = z.object({ material: materialSchema })
const materialsResponse = z.object({ materials: z.array(materialSchema) })
const versionResponse = z.object({ version: versionDetailSchema })
const versionWriteResponse = z.object({ version: versionDetailSchema, replayed: z.boolean() })
const blockResponse = z.object({ block: materialBlockSchema, version: versionSummarySchema })
const exportResponse = z.object({ export: materialExportSchema, replayed: z.boolean() })

// 草拟涉及模型调用，超时覆盖最长的模型响应时间。
const DRAFT_TIMEOUT_MS = 420_000

function idempotencyHeader(key: string) {
  if (!z.uuid().safeParse(key).success) {
    throw new Error('Idempotency-Key 须为 UUID。')
  }
  return { 'Idempotency-Key': key }
}

function assertMatterScope(matterId: string, material: { matter_id: string }) {
  if (material.matter_id !== matterId) {
    throw new Error('材料返回了其他事项的数据。')
  }
}

export async function listMaterials(matterId: string, signal: AbortSignal) {
  const response = await http.get<unknown>(`/matters/${matterId}/materials`, { signal })
  const { materials } = materialsResponse.parse(response.data)
  for (const material of materials) assertMatterScope(matterId, material)
  return materials
}

export async function createMaterial(
  matterId: string,
  input: CreateMaterialInput,
  signal: AbortSignal,
) {
  const response = await http.post<unknown>(`/matters/${matterId}/materials`, input, { signal })
  const { material } = materialResponse.parse(response.data)
  assertMatterScope(matterId, material)
  return material
}

export async function getMaterial(materialId: string, signal: AbortSignal) {
  const response = await http.get<unknown>(`/materials/${materialId}`, { signal })
  return materialResponse.parse(response.data).material
}

export async function draftVersion(
  materialId: string,
  input: DraftVersionInput,
  idempotencyKey: string,
  signal: AbortSignal,
) {
  const response = await http.post<unknown>(`/materials/${materialId}/versions`, input, {
    signal,
    headers: idempotencyHeader(idempotencyKey),
    timeout: DRAFT_TIMEOUT_MS,
  })
  return versionWriteResponse.parse(response.data)
}

export async function createManualVersion(
  materialId: string,
  input: ManualVersionInput,
  idempotencyKey: string,
  signal: AbortSignal,
) {
  const response = await http.post<unknown>(`/materials/${materialId}/versions/manual`, input, {
    signal,
    headers: idempotencyHeader(idempotencyKey),
  })
  return versionWriteResponse.parse(response.data)
}

export async function getVersion(versionId: string, signal: AbortSignal) {
  const response = await http.get<unknown>(`/material-versions/${versionId}`, { signal })
  return versionResponse.parse(response.data).version
}

export async function updateBlock(
  versionId: string,
  blockId: string,
  input: UpdateBlockInput,
  signal: AbortSignal,
) {
  const response = await http.patch<unknown>(
    `/material-versions/${versionId}/blocks/${blockId}`,
    input,
    { signal },
  )
  return blockResponse.parse(response.data)
}

export async function finalizeVersion(
  versionId: string,
  input: FinalizeInput,
  idempotencyKey: string,
  signal: AbortSignal,
) {
  const response = await http.post<unknown>(`/material-versions/${versionId}/finalize`, input, {
    signal,
    headers: idempotencyHeader(idempotencyKey),
  })
  return versionWriteResponse.parse(response.data)
}

export async function exportVersion(
  versionId: string,
  idempotencyKey: string,
  signal: AbortSignal,
) {
  const response = await http.post<unknown>(`/material-versions/${versionId}/exports`, undefined, {
    signal,
    headers: idempotencyHeader(idempotencyKey),
  })
  return exportResponse.parse(response.data)
}

export function exportDownloadPath(exportId: string) {
  const base = http.defaults.baseURL ?? '/api/v1'
  return `${base}/material-exports/${exportId}`
}

const cancelResponse = z.object({ cancelled: z.boolean(), material: materialSchema })

export async function cancelDraft(materialId: string, operationId: string, signal: AbortSignal) {
  const response = await http.post<unknown>(
    `/materials/${materialId}/operations/${z.uuid().parse(operationId)}/cancel`,
    undefined,
    { signal },
  )
  return cancelResponse.parse(response.data)
}
