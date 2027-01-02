import { useSyncExternalStore } from 'react'

// The shop's pages live behind the # of one address (/shop/#/cart). That part never reaches a server, so it works on a
// plain file host, which couldn't answer for an address like /shop/orders/123. Twenty lines instead of a router library.
export type Route =
  | { page: 'home'; category: string | null }
  | { page: 'search'; query: string }
  | { page: 'product'; sku: string }
  | { page: 'cart' }
  | { page: 'checkout' }
  | { page: 'orders' }
  | { page: 'order'; id: string }
  | { page: 'test-controls' }
  | { page: 'not-found' }

export const HOME: Route = { page: 'home', category: null }

export function parseRoute(hash: string): Route {
  const [path = '', question = ''] = hash.replace(/^#/, '').split('?')
  const [first = '', second = '', ...more] = path.split('/').filter((part) => part !== '')
  if (more.length > 0) return { page: 'not-found' }
  if (first === '') return { page: 'home', category: new URLSearchParams(question).get('category') }
  if (second === '') {
    if (first === 'search') return { page: 'search', query: new URLSearchParams(question).get('q') ?? '' }
    if (first === 'cart' || first === 'checkout' || first === 'orders') return { page: first }
    if (first === 'test-controls' && import.meta.env.VITE_DESKBASKET_MODE === 'demo') return { page: first }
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
      return route.category === null ? '#/' : `#/?category=${encodeURIComponent(route.category)}`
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
  // The state holds where on the page the visitor is: that means nothing on another page, which starts at its top
  const samePage = parseRoute(window.location.hash).page === route.page
  if (replace) window.history.replaceState(samePage ? window.history.state : null, '', hrefOf(route))
  else window.location.hash = hrefOf(route)
  tell()
}

// The button "Back" on a page: like the browser's own, but a visitor who came straight to this page stays in the shop
let visits = 0
export function goBack(): void {
  if (visits > 1) window.history.back()
  else navigate(HOME, { replace: true })
}

// Every visit of a page gets a number, kept in the browser's history. A page without one is new and starts at its top; one
// with a number was reached with Back or Forward, and is shown where the visitor left it.
const leftAt = new Map<number, number>()
let shown: number | null = null // the visit whose page is on the screen
export function placeOnPage(): number {
  const visit = (window.history.state as { visit?: number } | null)?.visit
  if (visit !== undefined) {
    shown = visit
    return leftAt.get(visit) ?? 0
  }
  visits += 1
  shown = Date.now() + visits
  window.history.replaceState({ visit: shown }, '')
  return 0
}
// Not by the address: after Back that is already the page before, and the browser scrolls the one still on the screen
export function rememberPlace(): void {
  if (shown !== null) leftAt.set(shown, window.scrollY)
}

export const useHash = (): string => useSyncExternalStore(subscribe, () => window.location.hash)
