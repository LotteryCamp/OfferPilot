import { AxiosError, AxiosHeaders } from 'axios'
import { describe, expect, it } from 'vitest'
import type { Fact } from '../../src/modules/facts/contracts'
import { factsUnchanged } from '../../src/modules/materials/draftFacts'
import { isOperationNotFound } from '../../src/modules/materials/errors'

const HASH = 'b1e4c7d9a0f2c3e5b7d9f1a3c5e7b9d1f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3'

function fact(id: string, versionNo: number, valueHash = HASH): Fact {
  return {
    fact_id: id,
    version_id: '00000000-0000-4000-8000-000000000000',
    category: 'basic',
    fact_key: 'name',
    title: null,
    value: {},
    value_text: 'x',
    trust_level: 'self',
    status: 'active',
    version_status: 'confirmed',
    version_no: versionNo,
    value_hash: valueHash,
    confirmed_at: null,
    superseded_at: null,
    revoked_at: null,
    created_at: '2026-01-01T00:00:00+00:00',
  }
}

describe('草拟前事实复核', () => {
  it('所选事实版本与值哈希一致时通过', () => {
    const shown = [fact('a', 1), fact('b', 2)]
    const latest = [fact('a', 1), fact('b', 2)]
    expect(factsUnchanged(shown, latest, ['a', 'b'])).toBe(true)
  })

  it('版本号或值哈希变化时判定为已变化', () => {
    const shown = [fact('a', 1)]
    expect(factsUnchanged(shown, [fact('a', 2)], ['a'])).toBe(false)
    expect(factsUnchanged(shown, [fact('a', 1, 'a'.repeat(64))], ['a'])).toBe(false)
  })

  it('所选事实消失或缺失时判定为已变化', () => {
    const shown = [fact('a', 1)]
    expect(factsUnchanged(shown, [], ['a'])).toBe(false)
    expect(factsUnchanged([], [fact('a', 1)], ['a'])).toBe(false)
  })
})

describe('取消操作的未登记判定', () => {
  function opError(status: number, code: string) {
    return new AxiosError('HTTP error', AxiosError.ERR_BAD_REQUEST, undefined, undefined, {
      status,
      statusText: '',
      data: { error: { code, message: 'x' } },
      headers: new AxiosHeaders(),
      config: { headers: new AxiosHeaders() },
    })
  }

  it('仅识别未登记操作的 404', () => {
    expect(isOperationNotFound(opError(404, 'material_operation_not_found'))).toBe(true)
    expect(isOperationNotFound(opError(404, 'material_not_found'))).toBe(false)
    expect(isOperationNotFound(opError(500, 'internal_error'))).toBe(false)
    expect(isOperationNotFound(new Error('network'))).toBe(false)
  })
})
