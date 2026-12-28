import type { ReactNode } from 'react'
import { loadProductsAgain, useCatalogue } from '../../data/catalogue'
import type { Product } from '../../shared/types'
import { ProductGrid, ProductGridLoading } from '../ProductGrid'
import { Trouble, TryAgain } from '../Trouble'

// Some of the products, or why there are none. Home and Search are this with a different choice
export function Shelf({ choose, nothing }: { choose: (products: Product[]) => Product[]; nothing: ReactNode }) {
  const { state, products } = useCatalogue()
  if (state === 'loading') return <ProductGridLoading />
  if (state === 'failed') {
    return (
      <Trouble title="We couldn't load products.">
        <TryAgain onClick={loadProductsAgain} />
      </Trouble>
    )
  }
  if (products.length === 0) {
    return (
      <Trouble title="No products are available right now.">
        <TryAgain onClick={loadProductsAgain} />
      </Trouble>
    )
  }
  const chosen = choose(products)
  return chosen.length === 0 ? nothing : <ProductGrid products={chosen} />
}
