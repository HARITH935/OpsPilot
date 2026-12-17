import type { CallLink, HealthSnapshot, Provenance, ServiceHealth } from '../types/health'

// Where the Overview gets its snapshot: a recording (the Pages build, ADR 0016) or the agent's GraphQL API through the
// gateway (12.2c). Both sit behind this type, so the page doesn't change.
export interface HealthSource {
  load(): Promise<HealthSnapshot>
  refreshMs?: number // ask again this often; absent = the numbers never change (a recording)
}

export const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const isNumberOrNull = (v: unknown): v is number | null => v === null || (typeof v === 'number' && Number.isFinite(v))

// Shared by every recording: says where the numbers come from and, for a recording, which CI run made them (ADR 0016).
// `what` names the document in the error message.
export function parseProvenance(provenance: unknown, what: string): Provenance {
  if (!isObject(provenance)) throw new Error(`${what}: no provenance`)
  if (provenance.kind !== 'recording' && provenance.kind !== 'live') throw new Error(`${what}: unknown kind`)
  if (typeof provenance.capturedAt !== 'string' || typeof provenance.note !== 'string') {
    throw new Error(`${what}: provenance needs capturedAt and note`)
  }
  if (provenance.kind === 'recording' && typeof provenance.runUrl !== 'string') {
    throw new Error(`${what}: a recording must link to the run that produced it (ADR 0016)`)
  }
  return {
    kind: provenance.kind,
    capturedAt: provenance.capturedAt,
    note: provenance.note,
    runUrl: typeof provenance.runUrl === 'string' ? provenance.runUrl : undefined,
    commit: typeof provenance.commit === 'string' ? provenance.commit : undefined,
  }
}

// Checks the shape of a snapshot instead of trusting it (the type vanishes at runtime), and says what is wrong.
export function parseSnapshot(data: unknown): HealthSnapshot {
  if (!isObject(data)) throw new Error('health snapshot: not an object')
  const { provenance, services, links } = data
  const parsedProvenance = parseProvenance(provenance, 'health snapshot')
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
  return { provenance: parsedProvenance, services: parsedServices, links: parsedLinks }
}

// Both fields in one request: they cost one Prometheus + Jaeger read on the agent (it caches them for 15 s, 12.3)
const HEALTH_QUERY = '{ serviceHealth { name requestsPerSecond errorShare p95Seconds } serviceLinks { caller callee calls } }'
const LIVE_NOTE = 'Read just now from Prometheus and Jaeger by the agent, through the gateway (GraphQL serviceHealth + serviceLinks).'
export const LIVE_REFRESH_MS = 15_000 // = Prometheus' scrape interval: asking more often only repeats the same numbers

// One anonymous GraphQL request: returns `data`, or throws a sentence a visitor can read (rate limit, HTTP error, or the
// agent's own masked error). Anonymous: no cookie is needed to read, so there is no CSRF header to send either.
export async function postGraphql(
  url: string,
  query: string,
  variables: Record<string, unknown> | undefined,
  fetchFn: typeof fetch = fetch,
): Promise<Record<string, unknown>> {
  const response = await fetchFn(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ query, variables }),
  })
  if (response.status === 429) {
    throw new Error(`${url} is rate-limited; try again in ${response.headers.get('Retry-After') ?? 'a few'} s`)
  }
  if (!response.ok) throw new Error(`${url} answered ${String(response.status)}`)
  const body: unknown = await response.json()
  if (!isObject(body)) throw new Error('GraphQL answer: not an object')
  // GraphQL answers 200 even when it failed: the reason is in `errors` (already masked by the agent)
  if (Array.isArray(body.errors) && body.errors.length > 0) {
    const first: unknown = body.errors[0]
    throw new Error(isObject(first) && typeof first.message === 'string' ? first.message : 'GraphQL answered with an error')
  }
  if (!isObject(body.data)) throw new Error('GraphQL answer: no data')
  return body.data
}

// The live numbers. `url` is the gateway's /graphql (the page's own origin: the Vite proxy in dev, the gateway in
// production).
export function graphqlSource(url: string, fetchFn: typeof fetch = fetch, now: () => Date = () => new Date()): HealthSource {
  return {
    refreshMs: LIVE_REFRESH_MS,
    async load() {
      const data = await postGraphql(url, HEALTH_QUERY, undefined, fetchFn)
      return parseSnapshot({
        provenance: { kind: 'live', capturedAt: now().toISOString(), note: LIVE_NOTE },
        services: data.serviceHealth,
        links: data.serviceLinks,
      })
    },
  }
}

// Live when it can be, the recording when it can't (no agent behind the gateway, Prometheus down, rate-limited).
// The recording stays labelled as one and says why it is shown: nothing is passed off as live (ADR 0016).
export function withFallback(primary: HealthSource, fallback: HealthSource): HealthSource {
  return {
    refreshMs: primary.refreshMs,
    async load() {
      try {
        return await primary.load()
      } catch (error) {
        const snapshot = await fallback.load()
        const why = error instanceof Error ? error.message : String(error)
        return { ...snapshot, provenance: { ...snapshot.provenance, note: `Live numbers unavailable (${why}). ${snapshot.provenance.note}` } }
      }
    },
  }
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
