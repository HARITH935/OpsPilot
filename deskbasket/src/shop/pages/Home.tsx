import type { Route } from '../../lib/router'
import { categoryOf } from '../categories'
import { CategoryLinks } from '../CategoryLinks'
import { Shelf } from './Shelf'

// All products, under the band with the page's title (Hero), or those of one category
export function Home({ route }: { route: Extract<Route, { page: 'home' }> }) {
  const category = categoryOf(route)
  return (
    <>
      {category !== undefined && <h1 className="mb-4 text-title sm:mb-8 lg:text-title-wide">{category.name}</h1>}
      <CategoryLinks route={route} look="chips" className="-mx-4 mb-4 sm:hidden" />
      <Shelf choose={(products) => (category ? products.filter(({ sku }) => category.skus.includes(sku)) : products)} nothing={null} />
    </>
  )
}
