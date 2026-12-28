import { useSyncExternalStore } from 'react'
import { WITH_SHOP } from '../config'

// The Command Center's pages (Part B section B11). The incident detail page lives under #/incidents/<id> (12.6).
const ALL_PAGES = [
  { id: 'replay', label: 'Replay' }, // only where DeskBasket stands beside OpsPilot (config.ts)
  { id: 'overview', label: 'Overview' },
  { id: 'incidents', label: 'Incidents' },
  { id: 'chaos-lab', label: 'Chaos Lab' },
  { id: 'evals', label: 'Evals' },
  { id: 'architecture', label: 'Architecture' },
] as const

export type PageId = (typeof ALL_PAGES)[number]['id']
export const PAGES: readonly { id: PageId; label: string }[] = WITH_SHOP ? ALL_PAGES : ALL_PAGES.slice(1)
const HOME: PageId = WITH_SHOP ? 'replay' : 'overview'

// Hash routing ("#/incidents"): the URL part after # never reaches a server, so it works on GitHub Pages, which has
// no server-side rewrites, and needs no router library.
export function pageFromHash(hash: string): PageId {
  const first = hash.replace(/^#\/?/, '').split('/')[0]
  return PAGES.find((page) => page.id === first)?.id ?? HOME
}

// "#/incidents/<id>" -> the id (the incident detail page, 12.6c); anything else -> null
export function incidentIdFromHash(hash: string): string | null {
  const [page, id] = hash.replace(/^#\/?/, '').split('/')
  if (page !== 'incidents' || !id) return null
  try {
    return decodeURIComponent(id)
  } catch {
    return null // a malformed % escape in the URL: show the list, not a crash
  }
}

const subscribe = (onChange: () => void): (() => void) => {
  window.addEventListener('hashchange', onChange)
  return () => {
    window.removeEventListener('hashchange', onChange)
  }
}

// Re-renders when the URL hash changes (React's hook for reading an outside store)
export const useCurrentPage = (): PageId =>
  pageFromHash(useSyncExternalStore(subscribe, () => window.location.hash))

export const useCurrentIncidentId = (): string | null =>
  incidentIdFromHash(useSyncExternalStore(subscribe, () => window.location.hash))
