import { useSyncExternalStore } from 'react'

// The shop's pages live behind the # of one address (/shop/#/cart). That part never reaches a server, so it works on a
// plain file host, which couldn't answer for an address like /shop/orders/123. Twenty lines instead of a router library.
export type Route =
  | { page: 'home' }
  | { page: 'search'; query: string }
  | { page: 'product'; sku: string }
  | { page: 'cart' }
  | { page: 'checkout' }
  | { page: 'orders' }
  | { page: 'order'; id: string }
  | { page: 'not-found' }

export function parseRoute(hash: string): Route {
  const [path = '', question = ''] = hash.replace(/^#/, '').split('?')
  const [first = '', second = '', ...more] = path.split('/').filter((part) => part !== '')
  if (more.length > 0) return { page: 'not-found' }
  if (first === '') return { page: 'home' }
  if (second === '') {
    if (first === 'search') return { page: 'search', query: new URLSearchParams(question).get('q') ?? '' }
    if (first === 'cart' || first === 'checkout' || first === 'orders') return { page: first }
    return { page: 'not-found' }
  }
  const value = decoded(second)
  if (value !== null && first === 'p') return { page: 'product', sku: value }
  if (value !== null && first === 'orders') return { page: 'order', id: value }
  return { page: 'not-found' }
}

function decoded(part: string): string | null {
  try {
    return decodeURIComponent(part)
  } catch {
    return null // half a % escape, from a link that was cut off
  }
}

export function hrefOf(route: Route): string {
  switch (route.page) {
    case 'home':
      return '#/'
    case 'search':
      return `#/search?q=${encodeURIComponent(route.query)}`
    case 'product':
      return `#/p/${encodeURIComponent(route.sku)}`
    case 'order':
      return `#/orders/${encodeURIComponent(route.id)}`
    case 'not-found':
      return '#/not-found'
    default:
      return `#/${route.page}`
  }
}

const listeners = new Set<() => void>()
const tell = (): void => {
  for (const listener of listeners) listener()
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  window.addEventListener('hashchange', listener)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('hashchange', listener)
  }
}

// replace: the Back button skips the address being left. For typing in the search box, where every letter is an address.
// The pages are told at once, in both cases: the browser reports a new address a moment later (a replaced one never), and
// the second letter of a fast typist would arrive while the search box still shows the text from before the first.
export function navigate(route: Route, { replace = false } = {}): void {
  if (replace) window.history.replaceState(null, '', hrefOf(route))
  else window.location.hash = hrefOf(route)
  tell()
}

export const useHash = (): string => useSyncExternalStore(subscribe, () => window.location.hash)
