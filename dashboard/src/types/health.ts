// What the Overview draws (Part B §B5.6 `serviceHealth`, plus the service links of the map). A snapshot is one moment.
// `null` = no data: a service without traffic in the window has no error share or latency (0 / 0), and that is not "0 %".

export interface ServiceHealth {
  name: string // the Prometheus `job`, e.g. "order-service"
  requestsPerSecond: number | null
  errorShare: number | null // share of 5xx answers, 0..1
  p95Seconds: number | null
}

export interface CallLink {
  caller: string
  callee: string
  calls: number // in the lookback window
}

// Where the numbers come from. ADR 0016: the public page must never pass anything off as live, and every recording
// links to the run that produced it.
export interface Provenance {
  kind: 'recording' | 'live'
  capturedAt: string // ISO time the numbers describe
  note: string
  runUrl?: string
  commit?: string
}

export interface HealthSnapshot {
  provenance: Provenance
  services: ServiceHealth[]
  links: CallLink[]
}

export type HealthStatus = 'healthy' | 'failing' | 'unknown'
