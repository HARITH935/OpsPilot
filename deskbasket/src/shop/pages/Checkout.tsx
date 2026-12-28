import { useEffect, useRef, useState } from 'react'
import { Button } from '../../components/ui/button'
import { Card } from '../../components/ui/card'
import { useCart } from '../../data/cart'
import { loadProducts, useCatalogue } from '../../data/catalogue'
import { placeOrder, useCheckout } from '../../data/checkout'
import { showCents } from '../../lib/money'
import { navigate, parseRoute } from '../../lib/router'
import { TEXT } from '../../mode'
import { estimateInCents, problemOf } from '../../shared/cart'
import type { ApiError } from '../../shared/types'
import { LinkButton } from '../LinkButton'
import { OrderItems } from '../OrderItems'
import { UNSURE, whyNotPlaced } from '../texts'
import { Trouble, TryAgain } from '../Trouble'

const order = (): void => {
  void placeOrder((id) => {
    // Not if the visitor has gone elsewhere meanwhile: the bar at the bottom shows them the order there
    if (parseRoute(window.location.hash).page === 'checkout') navigate({ page: 'order', id }, { replace: true })
  })
}

export function Checkout() {
  const lines = useCart()
  const { state, products } = useCatalogue()
  const checkout = useCheckout()
  useEffect(() => {
    void loadProducts() // what lies in the cart may have sold out since
  }, [])
  // The button that was pressed is switched off, and a message may take its place: the keyboard's focus stays right here,
  // and on a phone the whole message comes into view
  const answer = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (checkout.state !== 'sending' && checkout.state !== 'failed') return
    answer.current?.focus({ preventScroll: true })
    answer.current?.scrollIntoView({ block: 'nearest' })
  }, [checkout.state])
  const canOrder = state !== 'ready' || lines.every((line) => problemOf(line, products.find(({ sku }) => sku === line.sku)) === null)
  return (
    <>
      <h1 className="mb-6 text-title sm:mb-8 lg:text-title-wide">Checkout</h1>
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_400px] lg:gap-8">
        <section aria-label="Your order">
          <OrderItems items={lines} prices />
          <p className="mt-4 flex items-baseline justify-between gap-3">
            <span className="font-bold">Estimated total</span>
            <span className="text-heading font-extrabold tabular-nums">{showCents(estimateInCents(lines, products))}</span>
          </p>
        </section>
        <Card className="gap-6 overflow-hidden p-4 sm:p-6">
          <p role="status" className="sr-only">
            {checkout.state === 'sending' && TEXT.placing}
          </p>
          <Fact title="Deliver to" text="Demo Customer, 1 Sample Lane, Pretend City" />
          <Fact title="Pay with" text={TEXT.payWith} />
          <div ref={answer} tabIndex={-1}>
            {checkout.state === 'failed' ? (
              <NotPlaced error={checkout.error} againAt={checkout.againAt} />
            ) : checkout.state === 'unsure' ? (
              <Trouble title={UNSURE} className={AT_THE_BOTTOM}>
                <TryAgain onClick={order} />
                <LinkButton to={{ page: 'orders' }} secondary>
                  Check my orders
                </LinkButton>
              </Trouble>
            ) : (
              <div className="grid gap-3">
                <Button disabled={!canOrder || checkout.state === 'sending'} onClick={order}>
                  {checkout.state === 'sending' ? TEXT.placing : TEXT.place}
                </Button>
                {!canOrder && <p className="text-small text-muted">Some items need your attention first.</p>}
                <LinkButton to={{ page: 'cart' }} secondary>
                  Back to cart
                </LinkButton>
              </div>
            )}
          </div>
        </Card>
      </div>
    </>
  )
}

const AT_THE_BOTTOM = '-mx-4 -mb-4 rounded-t-none sm:-mx-6 sm:-mb-6' // of the card, from edge to edge

function Fact({ title, text }: { title: string; text: string }) {
  return (
    <div>
      <h2 className="text-body tracking-normal">{title}</h2>
      <p className="mt-1 text-muted">{text}</p>
    </div>
  )
}

function NotPlaced({ error, againAt }: { error: ApiError; againAt: number | null }) {
  const { title, body } = whyNotPlaced(error)
  const seconds = useSecondsUntil(againAt)
  return (
    <Trouble title={title} body={body} className={AT_THE_BOTTOM}>
      {error.kind !== 'rejected' && <TryAgain onClick={order} disabled={seconds > 0} />}
      <LinkButton to={{ page: 'cart' }} secondary>
        Back to cart
      </LinkButton>
      {seconds > 0 && (
        <p aria-live="off" className="w-full text-small tabular-nums">
          You can try again in {seconds} s
        </p>
      )}
    </Trouble>
  )
}

function useSecondsUntil(time: number | null): number {
  const left = (): number => (time === null ? 0 : Math.max(0, Math.ceil((time - Date.now()) / 1000)))
  const [seconds, setSeconds] = useState(left)
  useEffect(() => {
    if (time === null) return
    const count = (): void => { setSeconds(Math.max(0, Math.ceil((time - Date.now()) / 1000))) }
    count()
    const timer = setInterval(count, 250)
    return () => {
      clearInterval(timer)
    }
  }, [time])
  return seconds
}
