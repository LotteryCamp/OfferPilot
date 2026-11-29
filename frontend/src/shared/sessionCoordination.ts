const revisionKey = 'offerpilot:session-revision'
const changePrefix = 'offerpilot:session-change:'
const mutationLock = 'offerpilot:session-mutation'
const workspaceLock = 'offerpilot:workspace-request'
const CHANGE_STALE_MS = 15_000

export class SessionSyncError extends Error {}

export interface SessionRevision {
  revision: string
  changing: boolean
}

function storageAccess<T>(operation: (storage: Storage) => T): T {
  try {
    return operation(window.localStorage)
  } catch {
    throw new SessionSyncError('无法同步账户会话，请检查浏览器的站点存储设置。')
  }
}

function pendingKeys(storage: Storage): string[] {
  return Object.keys(storage).filter((key) => key.startsWith(changePrefix))
}

function stalePendingKeys(storage: Storage): string[] {
  const now = Date.now()
  return pendingKeys(storage).filter((key) => {
    const at = Number(storage.getItem(key))
    return !Number.isFinite(at) || now - at > CHANGE_STALE_MS
  })
}

export function readSessionRevision(): SessionRevision {
  return storageAccess((storage) => ({
    revision: storage.getItem(revisionKey) ?? 'initial',
    changing: pendingKeys(storage).length > 0,
  }))
}

export function isCurrentSessionRevision(expected: string | null, current: SessionRevision) {
  return expected !== null && !current.changing && expected === current.revision
}

export function onSessionRevisionChanged(handler: () => void) {
  function receive(event: StorageEvent) {
    if (event.key === null || event.key === revisionKey || event.key.startsWith(changePrefix)) {
      handler()
    }
  }
  window.addEventListener('storage', receive)
  return () => window.removeEventListener('storage', receive)
}

// Browsers without Web Locks serialize session-changing and workspace operations
// through a best-effort localStorage lock. Stale holders are reclaimed after a
// timeout so a closed or crashed tab cannot block later tabs.
function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

async function acquireStorageLock(name: string, signal?: AbortSignal): Promise<() => void> {
  const key = `offerpilot:lock:${name}`
  const token = crypto.randomUUID()
  while (true) {
    if (signal?.aborted) throw new DOMException('aborted', 'AbortError')
    const holder = storageAccess((storage) => storage.getItem(key))
    const now = Date.now()
    if (!holder) {
      const record = JSON.stringify({ token, at: now })
      storageAccess((storage) => storage.setItem(key, record))
      if (storageAccess((storage) => storage.getItem(key)) === record) {
        return () => {
          storageAccess((storage) => {
            if (storage.getItem(key) === record) storage.removeItem(key)
          })
        }
      }
      continue
    }
    let at = now
    try {
      at = JSON.parse(holder).at
    } catch {
      at = 0
    }
    if (now - at > CHANGE_STALE_MS) {
      storageAccess((storage) => storage.removeItem(key))
      continue
    }
    await sleep(50)
  }
}

function withLock<T>(
  name: string,
  mode: LockMode,
  operation: () => Promise<T>,
  signal?: AbortSignal,
) {
  if (navigator.locks) return navigator.locks.request(name, { mode, signal }, operation)
  return (async () => {
    const release = await acquireStorageLock(name, signal)
    try {
      return await operation()
    } finally {
      release()
    }
  })()
}

export function withWorkspaceRequest<T>(operation: () => Promise<T>, signal: AbortSignal) {
  return withLock(workspaceLock, 'shared', operation, signal)
}

export async function waitForStableSession(): Promise<string> {
  const current = readSessionRevision()
  if (!current.changing) return current.revision
  // With the mutation lock held, any remaining change marks belong to closed tabs.
  return withLock(mutationLock, 'exclusive', async () => {
    return storageAccess((storage) => {
      const pending = pendingKeys(storage)
      if (pending.length) {
        storage.setItem(revisionKey, crypto.randomUUID())
        for (const key of pending) storage.removeItem(key)
      }
      return storage.getItem(revisionKey) ?? 'initial'
    })
  })
}

export async function changeSession<T>(operation: () => Promise<T>) {
  return withLock(mutationLock, 'exclusive', async () => {
    const key = `${changePrefix}${crypto.randomUUID()}`
    storageAccess((storage) => {
      // Publish before any request that can change the shared session cookie.
      storage.setItem(key, String(Date.now()))
      if (navigator.locks) {
        for (const previous of pendingKeys(storage)) {
          if (previous !== key) storage.removeItem(previous)
        }
      } else {
        for (const previous of stalePendingKeys(storage)) {
          storage.removeItem(previous)
        }
      }
    })
    const revision = crypto.randomUUID()
    let result: T
    try {
      result = await withLock(workspaceLock, 'exclusive', operation)
    } finally {
      storageAccess((storage) => {
        // Keep the changing mark until the new revision is visible to every tab.
        storage.setItem(revisionKey, revision)
        storage.removeItem(key)
      })
    }
    return { result, revision }
  })
}
