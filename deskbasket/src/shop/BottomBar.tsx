import { House, Package, Search, ShoppingBasket, type LucideIcon } from 'lucide-react'
import { HOME, hrefOf, type Route } from '../lib/router'

const PLACES: { route: Route; label: string; Icon: LucideIcon }[] = [
  { route: HOME, label: 'Home', Icon: House },
  { route: { page: 'search', query: '' }, label: 'Search', Icon: Search },
  { route: { page: 'orders' }, label: 'My orders', Icon: Package },
  { route: { page: 'cart' }, label: 'Cart', Icon: ShoppingBasket },
]

// Who taps "Search" wants to type. It has to happen in the tap itself: a phone shows its keyboard for nothing else
const startTyping = (): void => {
  document.getElementById('phone-search')?.focus()
}

// A phone's navigation, where the thumb is
export function BottomBar({ route }: { route: Route }) {
  return (
    <nav aria-label="Main" className="grid grid-cols-4 border-t border-line bg-white sm:hidden">
      {PLACES.map(({ route: place, label, Icon }) => (
        <a
          key={label}
          href={hrefOf(place)}
          onClick={place.page === 'search' ? startTyping : undefined}
          aria-current={place.page === route.page ? 'page' : undefined}
          className="relative flex h-[56px] flex-col items-center justify-center text-note font-bold text-muted aria-[current=page]:text-abyss aria-[current=page]:before:absolute aria-[current=page]:before:inset-x-4 aria-[current=page]:before:top-0 aria-[current=page]:before:h-[3px] aria-[current=page]:before:rounded-b-control aria-[current=page]:before:bg-lagoon"
        >
          <Icon aria-hidden="true" className="size-[24px]" />
          {label}
        </a>
      ))}
    </nav>
  )
}
