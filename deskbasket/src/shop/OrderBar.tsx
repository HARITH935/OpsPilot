import { ArrowRight, Check, LoaderCircle, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useFollowing } from '../data/following'
import { useMyOrders } from '../data/myOrders'
import { hrefOf, type Route } from '../lib/router'
import type { Order } from '../shared/types'
import { inShort } from './steps'
import { shortNumber } from './texts'

const STAYS_FOR = 6000 // ms after the order is finished

// While an order is under way it can be seen from every page, and for a moment longer: how it ended is the point
export function OrderBar({ route }: { route: Route }) {
  const orders = useMyOrders()
  const underWay = orders.find(({ order }) => order.status === 'PENDING')?.order
  const [shown, setShown] = useState<string | null>(null)
  if (underWay !== undefined && underWay.id !== shown) setShown(underWay.id)

  const order = underWay ?? orders.find((each) => each.order.id === shown)?.order
  const onItsPage = route.page === 'order' && route.id === shown
  const finished = underWay === undefined && shown !== null
  useEffect(() => {
    if (!finished) return
    const timer = setTimeout(() => { setShown(null) }, onItsPage ? 0 : STAYS_FOR)
    return () => {
      clearTimeout(timer)
    }
  }, [finished, onItsPage])

  if (order === undefined || onItsPage || route.page === 'orders') return null
  return (
    <>
      <p role="status" className="sr-only">
        {finished && `Order ${shortNumber(order.id)}: ${inShort(order)}`}
      </p>
      <Bar order={order} />
    </>
  )
}

const SIGNS = { PENDING: LoaderCircle, CONFIRMED: Check, CANCELLED: X }
const COLOURS = { PENDING: 'animate-spin text-deep-teal', CONFIRMED: 'text-deep-teal', CANCELLED: 'text-rust' }

function Bar({ order }: { order: Order }) {
  const { state } = useFollowing(order.id)
  if (state === 'not-found' || state === 'lost-touch') return null // nobody knows how it is doing: then don't say it
  const Sign = SIGNS[order.status]
  return (
    <nav aria-label="Your order">
      <a
        href={hrefOf({ page: 'order', id: order.id })}
        className="mx-4 mb-2 flex h-[48px] items-center gap-3 rounded-control border border-lagoon bg-white px-4 text-small shadow-3 sm:mx-auto sm:w-[440px] sm:text-body"
      >
        <Sign aria-hidden="true" className={`size-[20px] shrink-0 ${COLOURS[order.status]}`} strokeWidth={2.5} />
        <span className="min-w-0 flex-1 truncate">
          <span className="font-bold">Order {shortNumber(order.id)}:</span> {inShort(order)}
        </span>
        <ArrowRight aria-hidden="true" className="size-[18px] shrink-0 text-deep-teal" />
      </a>
    </nav>
  )
}
