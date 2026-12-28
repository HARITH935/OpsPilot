import { CircleSlash, Hourglass } from 'lucide-react'
import { useEffect } from 'react'
import { Button } from '../../components/ui/button'
import { Card } from '../../components/ui/card'
import { Skeleton } from '../../components/ui/skeleton'
import { fixCart, removeFromCart, takeOneFromCart, useCart } from '../../data/cart'
import { loadProducts, loadProductsAgain, useCatalogue } from '../../data/catalogue'
import { showCents, showPrice, toCents } from '../../lib/money'
import { HOME, hrefOf, navigate } from '../../lib/router'
import { estimateInCents, problemOf, type LineProblem } from '../../shared/cart'
import type { CartLine, Product } from '../../shared/types'
import { addOrExplain } from '../addOrExplain'
import { LinkButton } from '../LinkButton'
import { Notice } from '../Notice'
import { ProductPicture } from '../pictures/ProductPicture'
import { Stepper } from '../Stepper'
import { Trouble, TryAgain } from '../Trouble'

const TITLE = 'mb-6 text-title sm:mb-8 lg:text-title-wide'

export function CartPage() {
  const lines = useCart()
  const { state, products } = useCatalogue()
  useEffect(() => {
    void loadProducts() // what lies in a cart may have sold out since
  }, [])

  if (lines.length === 0) {
    return (
      <Notice title="Your cart is empty.">
        <LinkButton to={HOME}>Browse products</LinkButton>
      </Notice>
    )
  }
  if (state !== 'ready') {
    return (
      <>
        <h1 className={TITLE}>Your cart</h1>
        {state === 'loading' ? (
          <div role="status" className="grid gap-3">
            <span className="sr-only">Loading your items…</span>
            {lines.map(({ sku }) => (
              <Skeleton key={sku} className="h-[104px] rounded-card" />
            ))}
          </div>
        ) : (
          <Trouble title="We couldn't check your items.">
            <TryAgain onClick={loadProductsAgain} />
          </Trouble>
        )}
      </>
    )
  }

  const rows = lines.map((line) => {
    const product = products.find(({ sku }) => sku === line.sku)
    return { line, product, problem: problemOf(line, product) }
  })
  const canFix = rows.some(({ problem }) => problem === 'too-many' || problem === 'sold-out')
  const canOrder = rows.every(({ problem }) => problem === null)
  return (
    <>
      <h1 className={TITLE}>Your cart</h1>
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_336px] lg:gap-8">
        <ul aria-label="Items in your cart" className="divide-y divide-line border-y border-line">
          {rows.map((row) => (
            <Row key={row.line.sku} {...row} />
          ))}
        </ul>
        <Card className="gap-4 p-4 sm:p-6 lg:sticky lg:top-[88px]">
          <p className="flex items-baseline justify-between gap-3">
            <span className="font-bold">Estimated total</span>
            <span className="text-heading font-extrabold tabular-nums">{showCents(estimateInCents(lines, products))}</span>
          </p>
          <p className="text-small text-muted">The final total is worked out when your order is placed. No shipping or tax.</p>
          {canFix && (
            <Button variant="secondary" onClick={() => { fixCart(products) }}>
              Fix quantities
            </Button>
          )}
          <Button disabled={!canOrder} onClick={() => { navigate({ page: 'checkout' }) }}>
            Checkout
          </Button>
          {!canOrder && <p className="text-small text-muted">Some items need your attention first.</p>}
        </Card>
      </div>
    </>
  )
}

function Row({ line, product, problem }: { line: CartLine; product: Product | undefined; problem: LineProblem | null }) {
  const { sku, qty } = line
  const name = product?.name ?? sku
  return (
    <li className="grid grid-cols-[72px_1fr] gap-x-4 gap-y-3 py-4 sm:grid-cols-[96px_1fr_136px_104px] sm:items-center">
      <div className="self-start rounded-control bg-mist-tint">
        <ProductPicture sku={sku} />
      </div>
      <div className="min-w-0">
        <h2 className="text-body leading-[1.3] font-bold tracking-normal">
          {product === undefined ? (
            name
          ) : (
            <a href={hrefOf({ page: 'product', sku })} className="rounded-control underline-offset-4 hover:underline">
              {name}
            </a>
          )}
        </h2>
        {product !== undefined && <p className="text-small text-muted tabular-nums">{showPrice(product.price)} each</p>}
        {problem !== null && <Problem problem={problem} available={product?.available ?? 0} />}
        <button
          type="button"
          aria-label={`Remove ${name}`}
          className="mt-1 cursor-pointer rounded-control py-1 text-small font-bold text-deep-teal underline underline-offset-4"
          onClick={() => {
            document.querySelector<HTMLElement>('main')?.focus({ preventScroll: true }) // this button is about to go
            removeFromCart(sku)
          }}
        >
          Remove
        </button>
      </div>
      {product !== undefined && (
        <div className="col-start-2 flex items-center justify-between gap-3 sm:contents">
          <Stepper name={name} qty={qty} onLess={() => { takeOneFromCart(sku) }} onMore={() => addOrExplain(product)} />
          <p className="text-right text-price font-bold tabular-nums">{showCents(qty * toCents(product.price))}</p>
        </div>
      )}
    </li>
  )
}

function Problem({ problem, available }: { problem: LineProblem; available: number }) {
  const text = { gone: 'This item is no longer sold here.', 'sold-out': 'Sold out', 'too-many': `Only ${String(available)} left` }[problem]
  const Sign = problem === 'too-many' ? Hourglass : CircleSlash
  return (
    <p className="mt-1 flex items-center gap-1 text-small font-bold text-rust">
      <Sign aria-hidden="true" className="size-[16px] shrink-0" /> {text}
    </p>
  )
}
