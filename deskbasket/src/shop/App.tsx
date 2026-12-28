import { useEffect, useRef } from 'react'
import { Button } from '../components/ui/button'
import { hrefOf, navigate, parseRoute, useHash, type Route } from '../lib/router'
import { TEXT } from '../mode'
import { Frame } from './Frame'
import { Notice } from './Notice'
import { ProductGridLoading } from './ProductGrid'

const TITLES: Record<Route['page'], string> = {
  home: 'DeskBasket',
  search: 'Search | DeskBasket',
  product: 'Product | DeskBasket',
  cart: 'Cart | DeskBasket',
  checkout: 'Checkout | DeskBasket',
  orders: 'My orders | DeskBasket',
  order: 'Your order | DeskBasket',
  'not-found': 'Page not found | DeskBasket',
}

const LinkButton = ({ to, children }: { to: Route; children: string }) => (
  <Button asChild>
    <a href={hrefOf(to)}>{children}</a>
  </Button>
)

function PageOf({ route }: { route: Route }) {
  switch (route.page) {
    case 'home':
      return (
        <>
          <h1 className="mb-6 text-title sm:mb-8 lg:text-title-wide">Desk gear, fast</h1>
          <ProductGridLoading />
        </>
      )
    case 'search':
      return (
        <>
          <h1 className="mb-6 text-title sm:mb-8 lg:text-title-wide">{route.query === '' ? 'All products' : `Results for "${route.query}"`}</h1>
          <ProductGridLoading />
        </>
      )
    case 'product':
      return (
        <Notice title="We can't find that product.">
          <LinkButton to={{ page: 'home' }}>Back to all products</LinkButton>
        </Notice>
      )
    case 'cart':
    case 'checkout': // nothing to check out: the cart says so
      return (
        <Notice title="Your cart is empty.">
          <LinkButton to={{ page: 'home' }}>Browse products</LinkButton>
        </Notice>
      )
    case 'orders':
      return (
        <Notice title="My orders" body={TEXT.noOrders}>
          <LinkButton to={{ page: 'home' }}>Browse products</LinkButton>
        </Notice>
      )
    case 'order':
      return (
        <Notice title="We can't find that order." body={TEXT.orderNotFound}>
          <LinkButton to={{ page: 'orders' }}>Go to my orders</LinkButton>
        </Notice>
      )
    case 'not-found':
      return (
        <Notice title="That page doesn't exist.">
          <LinkButton to={{ page: 'home' }}>Go home</LinkButton>
        </Notice>
      )
  }
}

// A new page starts at its top, and a screen reader hears its title. Not while somebody types in the search box, which
// takes them to the results after the first letter: the cursor stays where it is.
function useArrival(page: Route['page']): void {
  const before = useRef(page)
  useEffect(() => {
    document.title = TITLES[page]
    if (before.current === page) return
    before.current = page
    window.scrollTo(0, 0)
    if (document.activeElement instanceof HTMLInputElement) return
    const heading = document.querySelector<HTMLElement>('main h1')
    if (heading === null) return
    heading.tabIndex = -1
    heading.focus({ preventScroll: true })
  }, [page])
}

export function App() {
  const route = parseRoute(useHash())
  useArrival(route.page)
  useEffect(() => {
    if (route.page === 'checkout') navigate({ page: 'cart' }, { replace: true })
  }, [route.page])

  return (
    <Frame route={route} cartCount={0}>
      <PageOf route={route} />
    </Frame>
  )
}
