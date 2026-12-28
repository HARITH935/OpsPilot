import { useEffect, useSyncExternalStore } from 'react'
import type { Order } from '../shared/types'
import { asShopError, ShopError } from './errors'
import { source } from './index'
import { keepAnswer, myOrdersNow, useMyOrders } from './myOrders'
import { subscribe } from './storage'

// Follows orders until they are finished, wherever in the shop the visitor is. The backend can't call a web page, so the
// page asks: every second, for a minute. That a question fails says nothing about the order, and is never shown as if it did.
const FOLLOW_FOR = 60_000 // ms after the shop said yes
const PAUSE = 1000
const LONGER_PAUSE = 2000 // from the third failure in a row
const MAY_BE_MISSING_FOR = 5000 // a brand-new order can't always be read at once
const WAIT_IF_NOT_TOLD = 3 // seconds, after "too many requests"
const LONGEST_WAIT = 10
const AT_ONCE = 2 // orders asked about at the same time, when there are many

export interface Following {
  // slow: the minute is over and the order isn't finished. lost-touch: it is over, and the last questions failed
  state: 'following' | 'slow' | 'lost-touch' | 'not-found'
  failedInRow: number
  order: Order | null // the newest answer
}
const NOTHING_YET: Following = { state: 'following', failedInRow: 0, order: null }

const known = new Map<string, Following>()
const running = new Set<string>() // followed right now: never two questions about one order at a time
const listeners = new Set<() => void>()
const sleepers = new Set<() => void>()

function set(id: string, news: Partial<Following>): void {
  const before = known.get(id) ?? NOTHING_YET
  const now = { ...before, ...news }
  if (known.has(id) && JSON.stringify(now) === JSON.stringify(before)) return // most answers are no news
  known.set(id, now)
  for (const listener of listeners) listener()
}

async function follow(id: string, acceptedAt: number, until: number): Promise<void> {
  if (running.has(id)) return
  running.add(id)
  if (until > Date.now()) set(id, { state: 'following', failedInRow: 0 })
  let failedInRow = 0
  for (;;) {
    let toldToWait = 0
    const answer = await source.getOrder(id).catch(asShopError)
    if (!(answer instanceof ShopError)) {
      failedInRow = 0
      await keepAnswer(answer)
      set(id, { order: answer })
      if (answer.status !== 'PENDING') break
    } else if (answer.kind === 'not-found' || answer.kind === 'rejected') {
      if (Date.now() >= acceptedAt + MAY_BE_MISSING_FOR) {
        set(id, { state: 'not-found' })
        break
      }
    } else if (answer.kind === 'rate-limited') {
      toldToWait = Math.min(answer.retryAfterSeconds ?? WAIT_IF_NOT_TOLD, LONGEST_WAIT) * 1000
    } else {
      failedInRow += 1
    }
    const left = until - Date.now()
    if (left <= 0) {
      set(id, { state: failedInRow > 0 ? 'lost-touch' : 'slow', failedInRow })
      break
    }
    set(id, { failedInRow })
    if (toldToWait > 0) await new Promise((resolve) => setTimeout(resolve, toldToWait))
    else await sleep(Math.min(failedInRow >= 3 ? LONGER_PAUSE : PAUSE, left)) // the last question is asked as the minute ends
  }
  running.delete(id)
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    const wake = (): void => {
      clearTimeout(timer)
      sleepers.delete(wake)
      resolve()
    }
    const timer = setTimeout(wake, ms)
    sleepers.add(wake)
  })
}

// Called once, before the first page: goes on where a reload interrupted it, and follows every new order, also one that
// was placed in another tab
export function openOrders(): void {
  const followNewOnes = (): void => {
    for (const { order, acceptedAt } of myOrdersNow()) {
      const from = Date.parse(acceptedAt)
      if (order.status === 'PENDING' && !known.has(order.id) && Date.now() < from + FOLLOW_FOR) void follow(order.id, from, from + FOLLOW_FOR)
    }
  }
  followNewOnes()
  subscribe(followNewOnes)
  void askAboutTheRest()
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') for (const wake of [...sleepers]) wake() // back in this tab: ask at once
  })
}

// Unfinished orders whose minute is over: one question each, two at a time. Fifty at once would be over the backend's limit
let asking = false
async function askAboutTheRest(): Promise<void> {
  if (asking) return
  asking = true
  const waiting = myOrdersNow().filter(({ order }) => order.status === 'PENDING')
  const askNext = async (): Promise<void> => {
    for (let next = waiting.shift(); next !== undefined; next = waiting.shift()) await follow(next.order.id, Date.parse(next.acceptedAt), Date.now())
  }
  await Promise.all(Array.from({ length: AT_ONCE }, askNext))
  asking = false
}

// While "My orders" is open: how are the slow ones doing? Every 5 seconds, for 5 minutes at most
export function useNewsOfMyOrders(): void {
  useEffect(() => {
    const end = Date.now() + 5 * 60_000
    const timer = setInterval(() => {
      if (Date.now() < end && document.visibilityState === 'visible') void askAboutTheRest()
    }, 5000)
    void askAboutTheRest()
    return () => {
      clearInterval(timer)
    }
  }, [])
}

const listen = (listener: () => void): (() => void) => {
  listeners.add(listener)
  return () => listeners.delete(listener)
}
export const followingNow = (id: string): Following => known.get(id) ?? NOTHING_YET
export const useFollowing = (id: string): Following => useSyncExternalStore(listen, () => followingNow(id))

// One order, for its own page. It may also be somebody else's, opened from a link: then only the shop knows it
export function useOrder(id: string): Following & { askAgain: () => void } {
  const mine = useMyOrders().find(({ order }) => order.id === id)
  const following = useFollowing(id)
  const order = mine?.order ?? following.order
  const finished = order !== null && order.status !== 'PENDING'
  const from = mine === undefined ? null : Date.parse(mine.acceptedAt)
  useEffect(() => {
    if (!finished && !known.has(id)) void follow(id, from ?? 0, (from ?? Date.now()) + FOLLOW_FOR)
  }, [id, finished, from])
  return {
    ...following,
    order,
    askAgain: () => void follow(id, from ?? 0, Date.now() + FOLLOW_FOR),
  }
}
