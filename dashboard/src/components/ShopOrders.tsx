import { useEffect, useRef, useState } from 'react'
import { asEvents, EVENTS, type OrderEvent } from '../lib/bridge'
import { useShared } from '../lib/shopStore'

const SHOWN = 8
const time = new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit', second: '2-digit' })
const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })

const pieces = (count: number): string => (count === 1 ? '1 item' : `${String(count)} items`)

// What the shop said, in words. A failed one is no order: it never came to one
function words(event: OrderEvent): { what: string; more: string; bad: boolean } {
  switch (event.type) {
    case 'order-placed':
      return { what: 'Order placed', more: pieces(event.payload.items.reduce((sum, { qty }) => sum + qty, 0)), bad: false }
    case 'order-confirmed':
      return { what: 'Order confirmed', more: event.payload.totalAmount === null ? '' : dollars.format(event.payload.totalAmount), bad: false }
    case 'order-cancelled':
      return { what: 'Order cancelled', more: event.payload.reason.toLowerCase().replace(/_/g, ' '), bad: true }
    case 'order-failed':
      return { what: 'Order failed', more: event.payload.httpStatus === null ? 'no answer' : `error ${String(event.payload.httpStatus)}`, bad: true }
  }
}

// The visitor's own orders, as the shop in the other tab tells them. Real news from there, beside a replay of old news
export function ShopOrders({ since }: { since: number | null }) {
  const events = useShared(EVENTS, asEvents)
  // The shop's "See this in OpsPilot" leads here with the order's number. On a phone the list lies far down the page
  const [asked] = useState(() => new URLSearchParams(window.location.search).get('order'))
  const list = useRef<HTMLOListElement>(null)
  useEffect(() => {
    list.current?.querySelector('[aria-current]')?.scrollIntoView({ block: 'center' })
  }, [])
  const tries = events.filter(({ type, payload }) => (type === 'order-placed' || type === 'order-failed') && since !== null && Date.parse(payload.occurredAt) >= since)
  const failed = tries.filter(({ type }) => type === 'order-failed').length
  return (
    <section aria-labelledby="shop-orders" className="rounded-xl bg-slate-900 p-5 lg:sticky lg:top-6">
      <h2 id="shop-orders" className="text-lg font-bold text-white">
        Your orders in the shop
      </h2>
      {since !== null && (
        <p className="mt-1 text-sm text-slate-300">
          {tries.length === 0 ? 'None since the bad version went out. Place one now.' : `Since the bad version went out: ${String(tries.length)} tried, ${String(failed)} failed.`}
        </p>
      )}
      {events.length === 0 ? (
        since === null && <p className="mt-1 text-sm text-slate-300">None yet. Place one in the shop, and it shows up here at once.</p>
      ) : (
        <ol ref={list} aria-label="Newest first" className="mt-4 grid gap-3">
          {events.slice(-SHOWN).reverse().map((event) => {
            const { what, more, bad } = words(event)
            const isAsked = event.type !== 'order-failed' && event.payload.orderId === asked
            return (
              <li
                key={event.id}
                aria-current={isAsked || undefined}
                className={`flex flex-wrap items-baseline gap-x-2 border-l-4 py-1 pl-3 text-sm aria-[current]:bg-slate-700 aria-[current]:pr-3 ${bad ? 'border-rust' : 'border-sky-500'}`}
              >
                <span className="font-bold text-white">{what}</span>
                <span className="text-slate-300">{more}</span>
                <span className="ml-auto text-xs text-slate-400 tabular-nums">{time.format(new Date(event.payload.occurredAt))}</span>
              </li>
            )
          })}
        </ol>
      )}
      <a href="../shop/" target="_blank" rel="noopener" className="mt-5 inline-block rounded-lg border border-slate-600 px-4 py-2 text-sm font-bold text-white hover:bg-slate-800">
        Open the shop
      </a>
    </section>
  )
}
