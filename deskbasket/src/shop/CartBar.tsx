import { ArrowRight } from 'lucide-react'
import { useCart } from '../data/cart'
import { useCatalogue } from '../data/catalogue'
import { showCents } from '../lib/money'
import { hrefOf } from '../lib/router'
import { countAll, estimateInCents } from '../shared/cart'

// A phone's way to the cart, above the bottom bar for as long as something is in it
export function CartBar() {
  const lines = useCart()
  const { products } = useCatalogue()
  const count = countAll(lines)
  if (count === 0) return null
  return (
    <nav aria-label="Your cart" className="sm:hidden">
      <a href={hrefOf({ page: 'cart' })} className="mx-4 mb-2 flex h-[48px] items-center justify-between rounded-control bg-abyss px-4 font-bold text-white shadow-3">
        <span className="tabular-nums">
          {count} {count === 1 ? 'item' : 'items'} · {showCents(estimateInCents(lines, products))}
        </span>
        <span className="flex items-center gap-2 text-mist-blue">
          View cart <ArrowRight aria-hidden="true" className="size-[18px]" />
        </span>
      </a>
    </nav>
  )
}
