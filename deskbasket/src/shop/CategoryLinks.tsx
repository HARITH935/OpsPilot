import { cn } from '../lib/cn'
import { hrefOf, type Route } from '../lib/router'
import { CATEGORIES } from './categories'

const LOOKS = {
  // A phone: round chips in a row that scrolls sideways
  chips: {
    row: 'flex gap-2 overflow-x-auto px-4 py-1 [scrollbar-width:none]',
    link: 'flex h-[40px] items-center rounded-full whitespace-nowrap border border-edge bg-white px-4 text-small font-bold text-deep-teal aria-[current=true]:border-deep-teal aria-[current=true]:bg-deep-teal aria-[current=true]:text-white',
  },
  // A laptop: words under the header, the chosen one underlined
  words: {
    row: 'mx-auto flex h-[44px] max-w-[1168px] gap-6 px-6',
    link: 'relative flex h-full items-center rounded-control text-small font-bold text-deep-teal hover:text-abyss aria-[current=true]:text-abyss aria-[current=true]:after:absolute aria-[current=true]:after:inset-x-0 aria-[current=true]:after:bottom-0 aria-[current=true]:after:h-[3px] aria-[current=true]:after:bg-lagoon',
  },
}

// Links, not buttons: the chosen category is in the address, so Back and a reload keep it
export function CategoryLinks({ route, look, className }: { route: Route; look: keyof typeof LOOKS; className?: string }) {
  const chosen = route.page === 'home' ? route.category : undefined
  return (
    <nav aria-label="Categories" className={className}>
      <ul className={LOOKS[look].row}>
        {[{ id: null, name: 'All' }, ...CATEGORIES].map(({ id, name }) => (
          <li key={name} className={cn(look === 'words' && 'h-full')}>
            <a href={hrefOf({ page: 'home', category: id })} aria-current={chosen === id} className={LOOKS[look].link}>
              {name}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  )
}
