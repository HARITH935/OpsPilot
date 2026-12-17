import { useSyncExternalStore } from 'react'

// The Command Center's pages (Part B section B11). The incident detail page lives under #/incidents/<id> (12.6).
// `step` = the Phase 12 step that fills the page in.
export const PAGES = [
  { id: 'overview', label: 'Overview', step: '12.5', blurb: 'Live service map coloured by health, SLO cards and the traffic graph.' },
  { id: 'incidents', label: 'Incidents', step: '12.6', blurb: 'Every incident with severity, status and time to recover; open one for the agent’s reasoning, evidence and the Approve / Reject buttons.' },
  { id: 'chaos-lab', label: 'Chaos Lab', step: '12.7', blurb: 'Pick a public scenario and break the shop yourself, then watch OpsPilot detect and diagnose it. On GitHub Pages this replays a recorded incident.' },
  { id: 'evals', label: 'Evals', step: '12.8', blurb: 'The benchmark of the 12 chaos scenarios: root-cause accuracy, time to detect, remediation success.' },
  { id: 'architecture', label: 'Architecture', step: '12.8', blurb: 'The interactive system diagram with links to the repository.' },
] as const

export type PageId = (typeof PAGES)[number]['id']

// Hash routing ("#/incidents"): the URL part after # never reaches a server, so it works on GitHub Pages, which has
// no server-side rewrites, and needs no router library.
export function pageFromHash(hash: string): PageId {
  const first = hash.replace(/^#\/?/, '').split('/')[0]
  return PAGES.find((page) => page.id === first)?.id ?? 'overview'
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
