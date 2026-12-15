import type { CallLink, HealthSnapshot, Provenance, ServiceHealth } from '../types/health'

// Where the Overview gets its snapshot. Today: a recording (the Pages build, and every build until the GraphQL API
// of step 12.2 exists). Then a second source asks `serviceHealth` over GraphQL, behind the same type: the page
// doesn't change.
export interface HealthSource {
  load(): Promise<HealthSnapshot>
}

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const isNumberOrNull = (v: unknown): v is number | null => v === null || (typeof v === 'number' && Number.isFinite(v))

// Checks the shape of a snapshot instead of trusting it (the type vanishes at runtime), and says what is wrong.
export function parseSnapshot(data: unknown): HealthSnapshot {
  if (!isObject(data)) throw new Error('health snapshot: not an object')
  const { provenance, services, links } = data
  if (!isObject(provenance)) throw new Error('health snapshot: no provenance')
  if (provenance.kind !== 'recording' && provenance.kind !== 'live') throw new Error('health snapshot: unknown kind')
  if (typeof provenance.capturedAt !== 'string' || typeof provenance.note !== 'string') {
    throw new Error('health snapshot: provenance needs capturedAt and note')
  }
  if (provenance.kind === 'recording' && typeof provenance.runUrl !== 'string') {
    throw new Error('health snapshot: a recording must link to the run that produced it (ADR 0016)')
  }
  if (!Array.isArray(services) || !Array.isArray(links)) throw new Error('health snapshot: services and links must be lists')

  const parsedServices = services.map((s): ServiceHealth => {
    if (!isObject(s) || typeof s.name !== 'string' || s.name === '') throw new Error('health snapshot: a service has no name')
    const { requestsPerSecond, errorShare, p95Seconds } = s
    if (!isNumberOrNull(requestsPerSecond) || !isNumberOrNull(errorShare) || !isNumberOrNull(p95Seconds)) {
      throw new Error(`health snapshot: ${s.name} has a value that is neither a number nor null`)
    }
    return { name: s.name, requestsPerSecond, errorShare, p95Seconds }
  })
  const parsedLinks = links.map((l): CallLink => {
    if (!isObject(l) || typeof l.caller !== 'string' || typeof l.callee !== 'string' || typeof l.calls !== 'number') {
      throw new Error('health snapshot: a link needs caller, callee and calls')
    }
    return { caller: l.caller, callee: l.callee, calls: l.calls }
  })
  const parsedProvenance: Provenance = {
    kind: provenance.kind,
    capturedAt: provenance.capturedAt,
    note: provenance.note,
    runUrl: typeof provenance.runUrl === 'string' ? provenance.runUrl : undefined,
    commit: typeof provenance.commit === 'string' ? provenance.commit : undefined,
  }
  return { provenance: parsedProvenance, services: parsedServices, links: parsedLinks }
}

// `url` is relative to the page, so it works at the root of a domain and under /OpsPilot/ on GitHub Pages
export function recordedSource(url: string, fetchFn: typeof fetch = fetch): HealthSource {
  return {
    async load() {
      const response = await fetchFn(url)
      if (!response.ok) throw new Error(`${url} answered ${String(response.status)}`)
      return parseSnapshot(await response.json())
    },
  }
}
