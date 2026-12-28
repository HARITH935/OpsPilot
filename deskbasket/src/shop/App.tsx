import { useEffect, useRef } from 'react'
import { useCart } from '../data/cart'
import { useProductName } from '../data/catalogue'
import { useMyOrders } from '../data/myOrders'
import { useStorageBlocked } from '../data/storage'
import { HOME, navigate, parseRoute, placeOnPage, rememberPlace, useHash, type Route } from '../lib/router'
import { categoryOf } from './categories'
import { Frame } from './Frame'
import { Hero } from './Hero'
import { LinkButton } from './LinkButton'
import { Notice } from './Notice'
import { CartPage } from './pages/CartPage'
import { Checkout } from './pages/Checkout'
import { Home } from './pages/Home'
import { MyOrders } from './pages/MyOrders'
import { OrderPage } from './pages/OrderPage'
import { ProductPage } from './pages/ProductPage'
import { Search } from './pages/Search'
import { TestControls } from './pages/TestControls'
import { shortNumber } from './texts'
import { Trouble } from './Trouble'

const TITLES: Record<Route['page'], string> = {
  home: '',
  search: 'Search',
  product: 'Product',
  cart: 'Cart',
  checkout: 'Checkout',
  orders: 'My orders',
  order: 'Your order',
  'test-controls': import.meta.env.VITE_DESKBASKET_MODE === 'demo' ? 'For testing only' : '', // the live shop has no such page
  'not-found': 'Page not found',
}

function PageOf({ route }: { route: Route }) {
  switch (route.page) {
    case 'home':
      return <Home route={route} />
    case 'search':
      return <Search query={route.query} />
    case 'product':
      return <ProductPage sku={route.sku} />
    case 'cart':
      return <CartPage />
    case 'checkout':
      return <Checkout />
    case 'orders':
      return <MyOrders />
    case 'order':
      return <OrderPage key={route.id} id={route.id} />
    case 'test-controls':
      return import.meta.env.VITE_DESKBASKET_MODE === 'demo' && <TestControls />
    case 'not-found':
      return (
        <Notice title="That page doesn't exist.">
          <LinkButton to={HOME}>Go home</LinkButton>
        </Notice>
      )
  }
}

// What the browser's tab says
function useTitle(route: Route): void {
  const product = useProductName(route.page === 'product' ? route.sku : '')
  const category = categoryOf(route)?.name
  const mine = useMyOrders().some(({ order }) => route.page === 'order' && order.id === route.id)
  const title = product ?? category ?? (route.page === 'order' && mine ? `Order ${shortNumber(route.id)}` : TITLES[route.page])
  useEffect(() => {
    document.title = title === '' ? 'DeskBasket' : `${title} | DeskBasket`
  }, [title])
}

// A new page starts at its top, and a screen reader hears its title; Back leads to where the visitor was. Not while
// somebody types in the search box, which takes them to the results after the first letter: the cursor stays where it is.
function useArrival(address: string): void {
  const before = useRef<string | null>(null)
  useEffect(() => {
    const first = before.current === null
    if (before.current === address) return
    before.current = address
    const place = placeOnPage()
    if (first) return // the browser itself puts a reloaded page back where it was
    window.scrollTo(0, place)
    if (document.activeElement instanceof HTMLInputElement) return
    const heading = document.querySelector<HTMLElement>('main h1')
    if (heading === null) return
    heading.tabIndex = -1
    heading.focus({ preventScroll: true })
  }, [address])
  useEffect(() => {
    window.addEventListener('scroll', rememberPlace, { passive: true })
    window.addEventListener('click', rememberPlace, { capture: true }) // the browser reports a scroll only with its next frame
    return () => {
      window.removeEventListener('scroll', rememberPlace)
      window.removeEventListener('click', rememberPlace, { capture: true })
    }
  }, [])
}

export function App() {
  const route = parseRoute(useHash())
  const nothingToOrder = useCart().length === 0
  useTitle(route)
  useArrival(route.page === 'product' ? `product ${route.sku}` : route.page) // another category or search word is no new page
  useEffect(() => {
    if (route.page === 'checkout' && nothingToOrder) navigate({ page: 'cart' }, { replace: true })
  }, [route.page, nothingToOrder])

  if (useStorageBlocked()) {
    return (
      <Frame route={route}>
        <h1 className="sr-only">DeskBasket</h1>
        <Trouble title="Storage is blocked." body="Your browser blocks storage, so the shop can't run here." />
      </Frame>
    )
  }
  return (
    <Frame route={route} hero={route.page === 'home' && categoryOf(route) === undefined && <Hero />}>
      <PageOf route={route} />
    </Frame>
  )
}
