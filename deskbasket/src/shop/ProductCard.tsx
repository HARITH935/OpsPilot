import { Badge } from '../components/ui/badge'
import { Card } from '../components/ui/card'
import { cn } from '../lib/cn'
import { showPrice } from '../lib/money'
import { hrefOf } from '../lib/router'
import type { Product } from '../shared/types'
import { ProductPicture } from './pictures/ProductPicture'
import { QuickAdd } from './QuickAdd'
import { isScarce } from './StockNote'
import { useTilt } from './useTilt'

export function ProductCard({ product }: { product: Product }) {
  const { sku, name, price, available } = product
  const ref = useTilt()
  return (
    <Card ref={ref} className="relative h-full transition-[border-color,box-shadow] duration-200 hover:border-lagoon hover:shadow-3">
      <div className="relative overflow-hidden rounded-control bg-mist-tint">
        <ProductPicture sku={sku} className={cn('mx-auto aspect-[5/4] h-auto w-full', available === 0 && 'opacity-40')} />
        <span data-glare aria-hidden="true" className="absolute inset-0 bg-radial from-white/40 to-transparent to-60% opacity-0" />
        {isScarce(available) && (
          <Badge variant="attention" className="absolute top-2 left-2">
            {available === 0 ? 'Sold out' : `Only ${String(available)} left`}
          </Badge>
        )}
      </div>
      <h2 className="text-body leading-[1.3] font-bold tracking-normal">
        {/* The link's invisible sheet covers the whole card; the button below lies on top of it */}
        <a href={hrefOf({ page: 'product', sku })} className="after:absolute after:inset-0 after:rounded-card focus-visible:outline-none focus-visible:after:outline-3 focus-visible:after:outline-offset-2 focus-visible:after:outline-deep-teal">
          {name}
        </a>
      </h2>
      <div className="mt-auto flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-price font-bold tabular-nums">{showPrice(price)}</p>
        <div className="relative z-10">
          <QuickAdd product={product} />
        </div>
      </div>
    </Card>
  )
}
