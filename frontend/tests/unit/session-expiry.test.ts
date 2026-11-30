import { afterEach, describe, expect, it } from 'vitest'
import { createSessionExpiryTimer } from '../../src/modules/auth/sessionExpiry'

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

  it('超过定时器上限的长会话分段重排，到期后检查一次', async () => {
    const deadline = Date.now() + 250
    const checked: number[] = []
    const timer = createSessionExpiryTimer(
      () => new Date(deadline).toISOString(),
      () => {
        checked.push(Date.now())
        return Promise.resolve()
      },
      { maxDelay: 100 },
    )
    timers.push(timer)
    timer.refresh()

    await sleep(150)
    expect(checked).toEqual([])
    await sleep(200)
    expect(checked.length).toBe(1)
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

  it('已过本机显示有效期但服务仍确认会话时有间隔地继续核对', async () => {
    const deadline = Date.now() - 1_000
    const checked: number[] = []
    const timer = createSessionExpiryTimer(
      () => new Date(deadline).toISOString(),
      () => {
        checked.push(Date.now())
        return Promise.resolve()
      },
      { recheckDelay: 60 },
    )
    timers.push(timer)
    timer.refresh()

    await sleep(20)
    expect(checked.length).toBe(1)
    await sleep(90)
    expect(checked.length).toBeGreaterThanOrEqual(2)
  })
})
