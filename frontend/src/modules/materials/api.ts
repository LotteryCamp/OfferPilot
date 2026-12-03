import { z } from 'zod'
import { http } from '../../shared/http'
import {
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
const blockResponse = z.object({ block: z.unknown(), version: versionSummarySchema })
const exportResponse = z.object({ export: materialExportSchema, replayed: z.boolean() })

function idempotencyHeader(key: string) {
  return { 'Idempotency-Key': key }
}

export async function listMaterials(matterId: string, signal: AbortSignal) {
  const response = await http.get<unknown>(`/matters/${matterId}/materials`, { signal })
  return materialsResponse.parse(response.data).materials
}

export async function createMaterial(
  matterId: string,
  input: CreateMaterialInput,
  signal: AbortSignal,
) {
  const response = await http.post<unknown>(`/matters/${matterId}/materials`, input, { signal })
  return materialResponse.parse(response.data).material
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
  return `/api/v1/material-exports/${exportId}`
}
