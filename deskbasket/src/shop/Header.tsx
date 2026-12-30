import { ShoppingBasket } from 'lucide-react'
import { Mark } from '../components/Mark'
import { useCart } from '../data/cart'
import { cn } from '../lib/cn'
import { hrefOf, type Route } from '../lib/router'
import { useScrollingUp } from '../lib/scroll'
import { countAll } from '../shared/cart'
import { CategoryLinks } from './CategoryLinks'
import { SearchBox } from './SearchBox'

export function Header({ route }: { route: Route }) {
  const cartCount = countAll(useCart())
  const scrollingUp = useScrollingUp()
  return (
    <>
      <header className="on-abyss sticky top-0 z-30 bg-abyss text-white">
        <div className="mx-auto flex h-[56px] max-w-[1168px] items-center gap-6 px-4 sm:h-[64px] sm:px-6">
          <a href="#/" className="flex shrink-0 items-center gap-2 rounded-control">
            <Mark className="size-[32px]" />
            <span className="text-heading leading-none font-extrabold tracking-[-0.03em]">DeskBasket</span>
          </a>
          {/* Not in a window between a phone's and a laptop's width: there the search box needs the room */}
          <p className="min-w-0 text-note leading-tight text-mist-blue sm:hidden lg:block lg:border-l lg:border-deep-teal lg:pl-6">
            Deliver to:
            <br />
            <span className="font-bold text-white">Pretend City</span>
          </p>
          <div className="hidden min-w-0 flex-1 sm:block">
            <SearchBox route={route} />
          </div>
          <nav aria-label="Your shopping" className="ml-auto flex shrink-0 items-center gap-6">
            <a
              href={hrefOf({ page: 'orders' })}
              aria-current={route.page === 'orders' ? 'page' : undefined}
              className="hidden rounded-control font-bold underline-offset-4 hover:underline aria-[current=page]:underline sm:block"
            >
              My orders
            </a>
            <a href={hrefOf({ page: 'cart' })} data-cart className="relative flex h-[44px] items-center gap-2 rounded-control font-bold">
              <ShoppingBasket aria-hidden="true" className="size-[28px]" />
              <span className="sr-only md:not-sr-only">Cart</span>
              {cartCount > 0 ? (
                <span data-count className="min-w-[20px] rounded-full bg-lagoon px-1 text-center text-note leading-[20px] text-abyss tabular-nums">
                  {cartCount}
                  <span className="sr-only">{cartCount === 1 ? ' item' : ' items'}</span>
                </span>
              ) : (
                <span className="sr-only">empty</span>
              )}
            </a>
          </nav>
        </div>
      </header>
      <CategoryLinks route={route} look="words" className="hidden border-b border-line bg-white sm:block" />
      {/* On a phone the search box has a row of its own: gone while scrolling down, back while scrolling up */}
      <div className={cn('on-abyss sticky top-[56px] z-20 bg-abyss px-4 pb-3 transition-transform duration-200 sm:hidden', !scrollingUp && 'not-focus-within:-translate-y-[116px]')}>
        <SearchBox route={route} id="phone-search" />
      </div>
    </>
  )
}
