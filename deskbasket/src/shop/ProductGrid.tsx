import { Card } from '../components/ui/card'
import { Skeleton } from '../components/ui/skeleton'
import type { Product } from '../shared/types'
import { ProductCard } from './ProductCard'

const GRID = 'grid grid-cols-2 gap-3 sm:grid-cols-3 sm:gap-4 lg:grid-cols-4'

export function ProductGrid({ products }: { products: Product[] }) {
  return (
    <ul aria-label="Products" className={GRID}>
      {products.map((product) => (
        <li key={product.sku}>
          <ProductCard product={product} />
        </li>
      ))}
    </ul>
  )
}

// Ten products are about to appear, in the places they will take
export function ProductGridLoading() {
  return (
    <>
      <p role="status" className="sr-only">
        Loading products…
      </p>
      <div className={GRID}>
        {Array.from({ length: 10 }, (_, place) => (
          <Card key={place}>
            <Skeleton className="aspect-[5/4]" />
            <Skeleton className="h-[20px] w-4/5" />
            <div className="flex flex-col gap-2 md:flex-row md:items-center md:justify-between">
              <Skeleton className="h-[24px] w-1/3" />
              <Skeleton className="h-[40px] w-full md:w-[112px]" />
            </div>
          </Card>
        ))}
      </div>
    </>
  )
}
