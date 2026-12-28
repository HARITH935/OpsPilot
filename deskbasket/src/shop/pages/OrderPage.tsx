import type { ReactNode } from 'react'
import { toast } from 'sonner'
import { Button } from '../../components/ui/button'
import { Card } from '../../components/ui/card'
import { Skeleton } from '../../components/ui/skeleton'
import { putBack } from '../../data/cart'
import { useCatalogue } from '../../data/catalogue'
import { useOrder, type Following } from '../../data/following'
import { cn } from '../../lib/cn'
import { showPrice } from '../../lib/money'
import { HOME, navigate } from '../../lib/router'
import { showClock, showDay, showSeconds } from '../../lib/time'
import { TEXT } from '../../mode'
import type { Order, OrderItem } from '../../shared/types'
import { LinkButton } from '../LinkButton'
import { Notice } from '../Notice'
import { OrderItems } from '../OrderItems'
import { StepList } from '../StepList'
import { isUnclear, stepsOf } from '../steps'
import { LOST_TOUCH, PENDING, shortNumber, SLOW, WHY_CANCELLED } from '../texts'
import { Trouble } from '../Trouble'

const TO_MY_ORDERS = (
  <LinkButton to={{ page: 'orders' }} secondary>
    Go to my orders
  </LinkButton>
)

export function OrderPage({ id }: { id: string }) {
  const { order, state, failedInRow, askAgain } = useOrder(id)
  const finished = order !== null && order.status !== 'PENDING'
  if (state === 'not-found' && !finished) {
    return (
      <Notice title="We can't find that order." body={TEXT.orderNotFound}>
        <LinkButton to={{ page: 'orders' }}>Go to my orders</LinkButton>
      </Notice>
    )
  }
  const steps = order === null ? [] : stepsOf(order)
  return (
    <>
      <h1 className="text-title lg:text-title-wide">Order {shortNumber(id)}</h1>
      <p className="mt-2 mb-6 text-muted tabular-nums sm:mb-8">{order === null ? 'Looking for your order…' : `Placed ${showDay(order.createdAt)}`}</p>
      <Card className="gap-0 overflow-hidden p-0">
        <HowItGoes order={order} state={state} askAgain={askAgain} />
        <div className="grid gap-6 p-4 sm:p-8">
          {order !== null && <StepList steps={steps} />}
          {order === null && state === 'following' && (
            <div className="grid gap-6 sm:grid-cols-4">
              {[1, 2, 3, 4].map((step) => (
                <Skeleton key={step} className="h-[32px] sm:h-[88px]" />
              ))}
            </div>
          )}
          <p role="status" className="text-small text-muted empty:hidden">
            {state === 'following' && !finished && failedInRow >= 3 && 'Having trouble checking your order. Still trying…'}
          </p>
          {isUnclear(steps) && <p className="text-small text-muted">We can&apos;t tell which step it stopped at.</p>}
          {finished && (
            <p className="border-t border-line pt-4 text-small text-muted tabular-nums">
              Placed at {showClock(order.createdAt)}, finished at {showClock(order.updatedAt)}. It took {showSeconds(order.createdAt, order.updatedAt)}.
            </p>
          )}
        </div>
      </Card>
      {order !== null && (
        <section aria-label="What you ordered" className="mt-8 max-w-[640px]">
          <OrderItems items={order.items} />
          <p className="mt-4 flex items-baseline justify-between gap-3">
            <span className="font-bold">Total</span>
            <Total order={order} />
          </p>
        </section>
      )}
    </>
  )
}

function Total({ order: { totalAmount, status } }: { order: Order }) {
  if (totalAmount !== null) return <span className="text-heading font-extrabold tabular-nums">{showPrice(totalAmount)}</span>
  return status === 'PENDING' ? <span className="text-muted">Working out your total…</span> : <span>—</span>
}

function HowItGoes({ order, state, askAgain }: { order: Order | null; state: Following['state']; askAgain: () => void }) {
  if (order?.status === 'CANCELLED') {
    return (
      <Trouble title="Order cancelled." body={WHY_CANCELLED[order.cancelReason ?? 'TIMEOUT']} className="max-w-none rounded-none sm:p-8">
        <PutBack items={order.items} />
        {TO_MY_ORDERS}
      </Trouble>
    )
  }
  if (order?.status === 'CONFIRMED') {
    return (
      <Calm title="Order confirmed." body={TEXT.confirmed} className="bg-mist-blue">
        <LinkButton to={HOME}>Continue shopping</LinkButton>
      </Calm>
    )
  }
  if (state === 'slow' || state === 'lost-touch') {
    return (
      <Calm {...(state === 'slow' ? SLOW : LOST_TOUCH)}>
        <Button onClick={askAgain}>Check again</Button>
        {TO_MY_ORDERS}
      </Calm>
    )
  }
  return order !== null && <Calm {...PENDING} />
}

// Read out when it changes, and only then: not with every question the page asks
function Calm({ title, body, className, children }: { title: string; body: string; className?: string; children?: ReactNode }) {
  return (
    <div className={cn('flex flex-wrap items-center justify-between gap-4 bg-mist-tint p-4 sm:px-8 sm:py-6', className)}>
      <div aria-live="polite">
        <h2 className="text-heading leading-[1.3]">{title}</h2>
        <p className="mt-1">{body}</p>
      </div>
      {children !== undefined && <div className="flex flex-wrap gap-3">{children}</div>}
    </div>
  )
}

function PutBack({ items }: { items: OrderItem[] }) {
  const { state, products } = useCatalogue()
  const back = (): void => {
    if (!putBack(items, products)) toast('Some quantities changed because of stock.')
    navigate({ page: 'cart' })
  }
  return (
    <Button disabled={state !== 'ready'} onClick={back}>
      Put items back in cart
    </Button>
  )
}
