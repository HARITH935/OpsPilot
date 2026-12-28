import { isOrder, isRecord, isTime } from '../shared/guards'
import type { MyOrder, Order, OrderItem } from '../shared/types'
import { addEvent, sayStartAgain } from './bridge'
import { source } from './index'
import { alone, read, useStored, write } from './storage'

// The orders placed from this browser, newest first. The shop has no login, so nobody else can tell whose they are
const NAME = 'myOrders'
const MOST = 50

const isMyOrder = (value: unknown): value is MyOrder => isRecord(value) && isTime(value.acceptedAt) && isOrder(value.order)
const asMyOrders = (stored: unknown): MyOrder[] => (Array.isArray(stored) ? stored.filter(isMyOrder) : [])

export const myOrdersNow = (): MyOrder[] => read(NAME, asMyOrders)
export const useMyOrders = (): MyOrder[] => useStored(NAME, asMyOrders)

// The shop has said yes. What it said yes to is known, so the order can be shown before it is asked about
export function rememberOrder(id: string, items: OrderItem[]): Promise<void> {
  return alone(() => {
    const mine = myOrdersNow()
    if (mine.some(({ order }) => order.id === id)) return // a second try, and the first one had come through after all
    const acceptedAt = new Date().toISOString()
    const firstStep = source.mode === 'demo' ? { progress: 1 as const, stepTimes: { 1: acceptedAt } } : {} // or it would look like a live one until the first answer
    const order: Order = { id, status: 'PENDING', totalAmount: null, cancelReason: null, items, createdAt: acceptedAt, updatedAt: acceptedAt, ...firstStep }
    write(NAME, [{ acceptedAt, order }, ...mine].slice(0, MOST))
    addEvent('order-placed', id, acceptedAt, { orderId: id, items })
  })
}

// Keeps an answer about one of them. Most answers say what is known already
export async function keepAnswer(answer: Order): Promise<void> {
  const isNews = ({ order }: MyOrder): boolean => order.id === answer.id && order.status === 'PENDING' && JSON.stringify(order) !== JSON.stringify(answer)
  if (!myOrdersNow().some(isNews)) return
  await alone(() => {
    write(NAME, myOrdersNow().map((mine) => (isNews(mine) ? { ...mine, order: answer } : mine)))
    const { id, status, updatedAt, totalAmount, cancelReason } = answer
    if (status === 'CONFIRMED') addEvent('order-confirmed', id, updatedAt, { orderId: id, totalAmount })
    if (status === 'CANCELLED') addEvent('order-cancelled', id, updatedAt, { orderId: id, reason: cancelReason ?? 'UNKNOWN' })
  })
}

// Demo: forgets everything pretend, in every tab. Live: forgets the list; the orders stay in the shop's records. Every
// module that follows or shows orders starts again with the page
export function forgetMyOrders(): void {
  source.resetLocal()
  if (source.mode === 'demo') sayStartAgain()
  window.location.reload()
}
