import { Search } from 'lucide-react'
import { Input } from '../components/ui/input'
import { navigate, type Route } from '../lib/router'

// The words live in the address (#/search?q=usb), so a search can be shared and survives a reload
export function SearchBox({ route, id }: { route: Route; id?: string }) {
  const searching = route.page === 'search'
  return (
    <form
      role="search"
      className="w-full"
      onSubmit={(event) => {
        event.preventDefault() // the results are there already; Enter only puts a phone's keyboard away
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
        if (!searching) navigate({ page: 'search', query: '' })
      }}
    >
      <label className="relative block">
        <span className="sr-only">Search products</span>
        <Search aria-hidden="true" className="pointer-events-none absolute top-3 left-3 size-[20px] text-muted" />
        <Input
          id={id}
          type="search"
          placeholder="Search desk gear"
          autoComplete="off"
          className="pl-[40px]"
          value={searching ? route.query : ''}
          onChange={(event) => {
            navigate({ page: 'search', query: event.target.value }, { replace: searching })
          }}
        />
      </label>
    </form>
  )
}
