import { useCatalogue } from '../data/catalogue'
import { showCents, toCents } from '../lib/money'
import type { OrderItem } from '../shared/types'
import { ProductPicture } from './pictures/ProductPicture'

// What is being ordered, or was. Prices only before the order is placed: after that, its own total is what counts
export function OrderItems({ items, prices = false }: { items: OrderItem[]; prices?: boolean }) {
  const { products } = useCatalogue()
  return (
    <ul aria-label="Items" className="divide-y divide-line border-y border-line">
      {items.map(({ sku, qty }) => {
        const product = products.find((each) => each.sku === sku)
        return (
          <li key={sku} className="flex items-center gap-4 py-3">
            <div className="w-[56px] shrink-0 rounded-control bg-mist-tint">
              <ProductPicture sku={sku} />
            </div>
            <p className="min-w-0 flex-1 leading-[1.3]">
              <span className="font-bold">{product?.name ?? sku}</span>
              <span className="block text-small text-muted tabular-nums">
                {qty} {qty === 1 ? 'piece' : 'pieces'}
              </span>
            </p>
            {prices && product !== undefined && <p className="font-bold tabular-nums">{showCents(qty * toCents(product.price))}</p>}
          </li>
        )
      })}
    </ul>
  )
}
