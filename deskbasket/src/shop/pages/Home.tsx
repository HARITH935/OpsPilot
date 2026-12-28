import type { Route } from '../../lib/router'
import { CATEGORIES } from '../categories'
import { CategoryLinks } from '../CategoryLinks'
import { Shelf } from './Shelf'

export function Home({ route }: { route: Extract<Route, { page: 'home' }> }) {
  const category = CATEGORIES.find(({ id }) => id === route.category)
  return (
    <>
      <h1 className="text-title lg:text-title-wide">{category?.name ?? 'Desk gear, fast'}</h1>
      <CategoryLinks route={route} look="chips" className="-mx-4 mt-4 sm:hidden" />
      <div className="mt-6 sm:mt-8">
        <Shelf choose={(products) => (category ? products.filter(({ sku }) => category.skus.includes(sku)) : products)} nothing={null} />
      </div>
    </>
  )
}
