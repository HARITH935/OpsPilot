import { Minus, Plus } from 'lucide-react'
import { useRef } from 'react'
import { takeOneFromCart, useCart } from '../data/cart'
import { cn } from '../lib/cn'
import { countOf } from '../shared/cart'
import type { Product } from '../shared/types'
import { addOrExplain } from './addOrExplain'

// The button on a card: "Add", and once the product is in the cart, − 1 +. "Add" and "+" are the same button, so whoever
// uses the keyboard stays on it.
export function QuickAdd({ product }: { product: Product }) {
  const { sku, name, available } = product
  const qty = countOf(useCart(), sku)
  const adds = useRef<HTMLButtonElement>(null)

  if (available === 0 && qty === 0) {
    return <p className="flex h-[40px] items-center text-small font-bold text-muted">Not available</p>
  }
  const press = cn(
    'grid h-full cursor-pointer place-items-center rounded-control transition duration-150 active:scale-[0.96]',
    qty > 0 && 'focus-visible:-outline-offset-4 focus-visible:outline-mist-blue', // inside the dark bar, where it can be seen
  )
  return (
    <div className={cn('flex h-[40px] w-full items-center rounded-control font-bold sm:w-[112px]', qty > 0 ? 'bg-deep-teal text-white' : 'bg-lagoon text-abyss hover:shadow-2')}>
      {qty > 0 && (
        <>
          <button
            type="button"
            aria-label={`One less: ${name}`}
            className={cn(press, 'w-[40px]')}
            onClick={() => {
              if (qty === 1) adds.current?.focus() // this button is about to go
              takeOneFromCart(sku)
            }}
          >
            <Minus aria-hidden="true" className="size-[18px]" />
          </button>
          <span className="flex-1 text-center tabular-nums">
            <span className="sr-only">In your cart: </span>
            {qty}
          </span>
        </>
      )}
      <button ref={adds} type="button" aria-label={qty > 0 ? `One more: ${name}` : `Add ${name} to the cart`} className={cn(press, qty > 0 ? 'w-[40px]' : 'w-full')} onClick={({ currentTarget }) => addOrExplain(product, 1, currentTarget)}>
        {qty > 0 ? <Plus aria-hidden="true" className="size-[18px]" /> : 'Add'}
      </button>
    </div>
  )
}
