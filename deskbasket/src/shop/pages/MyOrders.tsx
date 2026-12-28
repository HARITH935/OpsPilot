import { Check, Clock, X } from 'lucide-react'
import { AskFirst } from '../../components/ui/dialog'
import { Badge } from '../../components/ui/badge'
import { useFollowing, useNewsOfMyOrders } from '../../data/following'
import { forgetMyOrders, useMyOrders } from '../../data/myOrders'
import { showPrice } from '../../lib/money'
import { HOME, hrefOf } from '../../lib/router'
import { showDay } from '../../lib/time'
import { TEXT } from '../../mode'
import { countAll } from '../../shared/cart'
import type { Order, OrderStatus } from '../../shared/types'
import { LinkButton } from '../LinkButton'
import { Notice } from '../Notice'
import { shortNumber } from '../texts'

export function MyOrders() {
  const orders = useMyOrders()
  useNewsOfMyOrders()
  if (orders.length === 0) {
    return (
      <Notice title="My orders" body={TEXT.noOrders}>
        <LinkButton to={HOME}>Browse products</LinkButton>
      </Notice>
    )
  }
  return (
    <>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3 sm:mb-8">
        <h1 className="text-title lg:text-title-wide">My orders</h1>
        <AskFirst button={TEXT.forget} question={TEXT.forgetAsk} yes={TEXT.forget} onYes={forgetMyOrders} />
      </div>
      <ul aria-label="Your orders, newest first" className="divide-y divide-line border-y border-line">
        {orders.map(({ order }) => (
          <Row key={order.id} order={order} />
        ))}
      </ul>
    </>
  )
}

const CHIPS: Record<OrderStatus, { word: string; look: 'open' | 'calm' | 'attention'; Sign: typeof Check }> = {
  PENDING: { word: 'Pending', look: 'open', Sign: Clock },
  CONFIRMED: { word: 'Confirmed', look: 'calm', Sign: Check },
  CANCELLED: { word: 'Cancelled', look: 'attention', Sign: X },
}

function Row({ order }: { order: Order }) {
  const { id, status, items, totalAmount, createdAt } = order
  const { state } = useFollowing(id)
  const { word, look, Sign } = CHIPS[status]
  const count = countAll(items)
  return (
    <li>
      <a
        href={hrefOf({ page: 'order', id })}
        className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1 py-4 underline-offset-4 hover:underline sm:grid-cols-[96px_1fr_auto_104px_120px]"
      >
        <span className="font-extrabold">{shortNumber(id)}</span>
        <span className="row-start-2 text-small text-muted tabular-nums sm:row-start-auto sm:text-body">{showDay(createdAt)}</span>
        <span className="flex items-center justify-end gap-2">
          {status === 'PENDING' && (state === 'lost-touch' || state === 'not-found') && <span className="text-small text-muted">Couldn&apos;t refresh</span>}
          <Badge variant={look} className="py-1">
            <Sign aria-hidden="true" className="size-[14px]" strokeWidth={3} /> {word}
          </Badge>
        </span>
        <span className="col-start-2 row-start-2 text-right text-small tabular-nums sm:col-start-auto sm:row-start-auto sm:text-body">
          {count} {count === 1 ? 'item' : 'items'}
          <span className="sm:hidden">, {totalAmount === null ? '—' : showPrice(totalAmount)}</span>
        </span>
        <span className="hidden text-right font-bold tabular-nums sm:block">{totalAmount === null ? '—' : showPrice(totalAmount)}</span>
      </a>
    </li>
  )
}
