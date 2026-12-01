import { afterEach, describe, expect, it } from 'vitest'
import { createSessionExpiryTimer, sessionExpiryDelay } from '../../src/modules/auth/sessionExpiry'

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

describe('会话到期调度', () => {
  const timers: Array<ReturnType<typeof createSessionExpiryTimer>> = []
  afterEach(() => {
    for (const timer of timers) timer.dispose()
    timers.length = 0
  })

  it('在实际到期时刻检查会话', async () => {
    const deadline = Date.now() + 60
    const checked: number[] = []
    const timer = createSessionExpiryTimer(
      () => new Date(deadline).toISOString(),
      () => {
        checked.push(Date.now())
        return Promise.resolve()
      },
    )
    timers.push(timer)
    timer.refresh()

    await sleep(30)
    expect(checked).toEqual([])
    await sleep(80)
    expect(checked.length).toBe(1)
  })

  it('长会话按浏览器定时器上限分段，到期复核以固定间隔重试', () => {
    const maxDelay = 2_147_000_000
    const remaining = 30 * 24 * 60 * 60 * 1_000
    const firstDelay = sessionExpiryDelay(remaining, false)
    expect(firstDelay).toBe(maxDelay)
    expect(sessionExpiryDelay(remaining - firstDelay, false)).toBe(remaining - firstDelay)
    expect(sessionExpiryDelay(0, false)).toBe(0)
    expect(sessionExpiryDelay(-1_000, true)).toBe(10_000)
  })

  it('重新排期后上一会话的定时器不会触发', async () => {
    let deadline = Date.now() + 60
    const checked: number[] = []
    const timer = createSessionExpiryTimer(
      () => new Date(deadline).toISOString(),
      () => {
        checked.push(Date.now())
        return Promise.resolve()
      },
    )
    timers.push(timer)
    timer.refresh()
    deadline = Date.now() + 220
    timer.refresh()

    await sleep(90)
    expect(checked).toEqual([])
    await sleep(220)
    expect(checked.length).toBe(1)
  })

  it('退出和组件销毁都会停止到期检查', async () => {
    let expiry: string | undefined = new Date(Date.now() + 50).toISOString()
    const checked: number[] = []
    const timer = createSessionExpiryTimer(
      () => expiry,
      () => {
        checked.push(Date.now())
        return Promise.resolve()
      },
    )
    timers.push(timer)
    timer.refresh()
    expiry = undefined
    timer.refresh()
    await sleep(80)
    expect(checked).toEqual([])

    expiry = new Date(Date.now() + 150).toISOString()
    timer.refresh()
    timer.dispose()
    await sleep(200)
    expect(checked).toEqual([])
  })
})
