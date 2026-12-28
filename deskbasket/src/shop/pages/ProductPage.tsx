import { ArrowLeft } from 'lucide-react'
import { useState } from 'react'
import { Button } from '../../components/ui/button'
import { Skeleton } from '../../components/ui/skeleton'
import { useCart } from '../../data/cart'
import { useProduct } from '../../data/catalogue'
import { showPrice } from '../../lib/money'
import { goBack, HOME, hrefOf } from '../../lib/router'
import { countOf, refusalOf } from '../../shared/cart'
import type { Product } from '../../shared/types'
import { addOrExplain, explain } from '../addOrExplain'
import { DESCRIPTIONS } from '../descriptions'
import { LinkButton } from '../LinkButton'
import { Notice } from '../Notice'
import { PictureTurner } from '../pictures/PictureTurner'
import { Stepper } from '../Stepper'
import { StockNote } from '../StockNote'
import { Trouble, TryAgain } from '../Trouble'

const COLUMNS = 'grid gap-6 sm:grid-cols-2 sm:gap-12'

export function ProductPage({ sku }: { sku: string }) {
  const found = useProduct(sku)
  if (found.state === 'not-found') {
    return (
      <Notice title="We can't find that product.">
        <LinkButton to={HOME}>Back to all products</LinkButton>
      </Notice>
    )
  }
  return (
    <>
      <Button variant="secondary" size="small" className="mb-4" onClick={goBack}>
        <ArrowLeft aria-hidden="true" /> Back
      </Button>
      {found.state === 'loading' && <Loading />}
      {found.state === 'failed' && (
        <>
          <h1 className="sr-only">Product</h1>
          <Trouble title="We couldn't load this product.">
            <TryAgain onClick={found.again} />
          </Trouble>
        </>
      )}
      {found.state === 'ready' && <Details key={sku} product={found.product} />}
    </>
  )
}

function Loading() {
  return (
    <div className={COLUMNS}>
      <Skeleton className="aspect-[4/3] rounded-card sm:aspect-[6/5]" />
      <div>
        <h1 role="status" className="sr-only">
          Loading the product…
        </h1>
        <Skeleton className="h-[40px] w-4/5" />
        <Skeleton className="mt-4 h-[24px] w-1/4" />
        <Skeleton className="mt-6 h-[72px] w-full" />
        <Skeleton className="mt-6 h-[44px] w-3/5" />
      </div>
    </div>
  )
}

function Details({ product }: { product: Product }) {
  const { sku, name, price, available } = product
  const lines = useCart()
  const inCart = countOf(lines, sku)
  const [qty, setQty] = useState(1)
  const soldOut = available === 0

  return (
    <div className={COLUMNS}>
      <PictureTurner sku={sku} name={name} />
      <div className="sm:pt-6">
        <h1 className="text-title lg:text-title-wide">{name}</h1>
        <p className="mt-3 text-heading font-bold tabular-nums">{showPrice(price)}</p>
        <p className="mt-4 max-w-[52ch] text-muted">{DESCRIPTIONS[sku]}</p>
        <div className="mt-6">
          <StockNote available={available} />
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          {!soldOut && (
            <Stepper
              name={name}
              qty={qty}
              leastIsOne
              onLess={() => { setQty(qty - 1) }}
              onMore={() => {
                const refusal = refusalOf(lines, product, qty + 1)
                if (refusal === null) setQty(qty + 1)
                else explain(refusal)
              }}
            />
          )}
          <Button
            disabled={soldOut}
            className="min-w-[160px]"
            onClick={({ currentTarget }) => {
              if (addOrExplain(product, qty, currentTarget)) setQty(1)
            }}
          >
            {soldOut ? 'Sold out' : 'Add to cart'}
          </Button>
        </div>
        <p role="status" className="mt-4 min-h-[1.55em]">
          {inCart > 0 && (
            <>
              {inCart} in your cart.{' '}
              <a href={hrefOf({ page: 'cart' })} className="font-bold text-deep-teal underline underline-offset-4">
                View cart
              </a>
            </>
          )}
        </p>
      </div>
    </div>
  )
}
