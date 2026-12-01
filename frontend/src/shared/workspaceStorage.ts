let workspaceOwner: string | null = null

export function setWorkspaceStorageOwner(owner: string | null) {
  workspaceOwner = owner
}

export function workspaceStorageKey(key: string) {
  if (!workspaceOwner) throw new Error('当前会话尚未确认，请重新登录。')
  return `offerpilot:account:${workspaceOwner}:${key}`
}

// Call after the server has confirmed access to the resource identified by these keys.
export function readWorkspaceOperation<T>(
  key: string,
  legacyKey: string,
  parse: (raw: string) => T,
): T | null {
  const scopedKey = workspaceStorageKey(key)
  const current = sessionStorage.getItem(scopedKey)
  if (current !== null) return parse(current)
  const legacy = sessionStorage.getItem(legacyKey)
  if (legacy === null) return null
  const operation = parse(legacy)
  sessionStorage.setItem(scopedKey, legacy)
  sessionStorage.removeItem(legacyKey)
  return operation
}
