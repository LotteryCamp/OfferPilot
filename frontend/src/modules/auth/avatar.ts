import { http } from '../../shared/http'

const baseUrl = (http.defaults.baseURL ?? '/api/v1').replace(/\/$/, '')

export function avatarUrl(version: string | null): string | null {
  return version ? `${baseUrl}/auth/avatar?v=${encodeURIComponent(version)}` : null
}
