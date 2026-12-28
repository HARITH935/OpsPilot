import { ShoppingBasket } from 'lucide-react'
import { Mark } from '../components/Mark'
import { hrefOf, type Route } from '../lib/router'
import { SearchBox } from './SearchBox'

export function Header({ route, cartCount }: { route: Route; cartCount: number }) {
  const items = `${String(cartCount)} ${cartCount === 1 ? 'item' : 'items'}`
  return (
    <>
      <header className="on-abyss sticky top-0 z-30 bg-abyss text-white">
        <div className="mx-auto flex h-[56px] max-w-[1168px] items-center gap-6 px-4 sm:h-[64px] sm:px-6">
          <a href="#/" className="flex shrink-0 items-center gap-2 rounded-control">
            <Mark className="size-[32px]" />
            <span className="text-heading leading-none font-extrabold tracking-[-0.03em]">DeskBasket</span>
          </a>
          <p className="min-w-0 text-note leading-tight text-mist-blue sm:border-l sm:border-deep-teal sm:pl-6">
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
            <a href={hrefOf({ page: 'cart' })} aria-label={`Cart, ${items}`} className="relative flex h-[44px] items-center gap-2 rounded-control font-bold">
              <ShoppingBasket aria-hidden="true" className="size-[28px]" />
              <span className="hidden sm:inline">Cart</span>
              {cartCount > 0 && (
                <span className="min-w-[20px] rounded-full bg-lagoon px-1 text-center text-note leading-[20px] text-abyss tabular-nums">{cartCount}</span>
              )}
            </a>
          </nav>
        </div>
      </header>
      {/* On a phone the search box has a row of its own, which scrolls away */}
      <div className="on-abyss bg-abyss px-4 pb-3 sm:hidden">
        <SearchBox route={route} />
      </div>
    </>
  )
}
