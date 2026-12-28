import { REPO_URL } from '../config'

// The system diagram of the Architecture page (Part B1), as plain data so it can be tested: what each part is, whether
// it is BUILT or still PLANNED (and in which phase), where its code lives, and who talks to whom. The page must never
// show a planned part as working (ADR 0016: nothing here runs as a public production system).

export type Plane = 'outside' | 'data' | 'control'
export type PartStatus = 'built' | 'planned'

export interface Part {
  id: string
  label: string
  plane: Plane
  status: PartStatus
  phase?: string // planned parts: the phase that builds them
  summary: string // what it is and why it is here, in plain words
  repo?: string // the folder or file in the repository (no leading slash)
  frame?: string // a smaller frame inside the plane that groups it with others (FRAMES)
  x: number
  y: number
}

// An arrow: `from` calls / sends to `to`. Either end may also be a frame's id (FRAMES): "the whole data plane", "all
// three shop services".
export interface Flow {
  from: string
  to: string
  label?: string
  via?: 'left' | 'right' // route round that side of the boxes in between (two boxes far apart in one column)
}

export interface FrameBox {
  id: string
  label: string
  blurb: string
  x: number
  y: number
  width: number
  height: number
  titleAtBottom?: boolean
}

export const PART_WIDTH = 176
export const PART_HEIGHT = 64

export const PLANES: FrameBox[] = [
  {
    id: 'data-plane',
    label: 'Data plane',
    blurb: 'The shop that is being watched (the patient)',
    x: 195,
    y: -50,
    width: 961,
    height: 430,
  },
  {
    id: 'control-plane',
    label: 'Control plane',
    blurb: 'What watches, diagnoses and fixes it (the doctor)',
    x: 195,
    y: 470,
    width: 1181,
    height: 310,
    titleAtBottom: true, // arrows from the dashboard and chaos run up through the top left: keep the title clear of them
  },
]

// A frame inside a plane: parts that act together. The three services share their arrows to Kafka and PostgreSQL.
export const GROUPS: FrameBox[] = [
  {
    id: 'shop-services',
    label: 'Shop services',
    blurb: 'one saga over Kafka',
    x: 645,
    y: 0,
    width: 216,
    height: 340,
  },
]

export const FRAMES: FrameBox[] = [...PLANES, ...GROUPS]

export const PARTS: Part[] = [
  {
    id: 'visitors',
    label: 'Visitors & Locust',
    plane: 'outside',
    status: 'built',
    summary:
      'People opening the Command Center, and Locust, which sends the shop steady synthetic traffic so there is always something to watch.',
    repo: 'loadgen',
    x: 0,
    y: 150,
  },
  {
    id: 'traefik',
    label: 'Traefik (front door)',
    plane: 'data',
    status: 'built',
    summary:
      'The front door of the cluster: it turns the visitor’s request into a call to the API gateway and passes on the real client address (needed for rate limiting).',
    repo: 'deploy/k3s/traefik-values.yaml',
    x: 215,
    y: 150,
  },
  {
    id: 'gateway',
    label: 'API Gateway',
    plane: 'data',
    status: 'built',
    summary:
      'One entry point for everything: JWT login (GitHub OAuth), a Redis sliding-window rate limiter, timeouts and circuit breakers, and the routes to the three services and to the agent’s GraphQL.',
    repo: 'services/api-gateway',
    x: 430,
    y: 150,
  },
  {
    id: 'order',
    label: 'order-service',
    plane: 'data',
    frame: 'shop-services',
    status: 'built',
    summary: 'Takes an order and runs the saga: PENDING until stock and payment answer, then CONFIRMED or CANCELLED within 30 s.',
    repo: 'services/order-service',
    x: 665,
    y: 56,
  },
  {
    id: 'inventory',
    label: 'inventory-service',
    plane: 'data',
    frame: 'shop-services',
    status: 'built',
    summary: 'Products and stock: reserves stock for an order (optimistic locking) and caches product reads in Redis.',
    repo: 'services/inventory-service',
    x: 665,
    y: 160,
  },
  {
    id: 'payment',
    label: 'payment-service',
    plane: 'data',
    frame: 'shop-services',
    status: 'built',
    summary: 'A simulated payment provider whose failure rate and latency can be dialled up, which is how chaos makes it fail.',
    repo: 'services/payment-service',
    x: 665,
    y: 264,
  },
  {
    id: 'redis',
    label: 'Redis (data plane)',
    plane: 'data',
    status: 'built',
    summary: 'The gateway’s rate-limit counters and inventory’s product cache. It is a cache: losing it slows the shop but doesn’t stop it.',
    repo: 'deploy/helm/redis',
    x: 430,
    y: 0,
  },
  {
    id: 'kafka',
    label: 'Kafka',
    plane: 'data',
    status: 'built',
    summary:
      'The services never call each other: they publish events (orders, inventory, payments) through a transactional outbox, and the anomaly detector’s alarms travel here too.',
    repo: 'deploy/helm/kafka',
    x: 960,
    y: 240,
  },
  {
    id: 'postgres',
    label: 'PostgreSQL',
    plane: 'data',
    status: 'built',
    summary: 'One database per service, and the agent’s own database for its incident checkpoints and incident history.',
    repo: 'deploy/helm/postgres',
    x: 960,
    y: 80,
  },
  {
    id: 'dashboard',
    label: 'Command Center',
    plane: 'control',
    status: 'built',
    summary: 'This page. A React app that shows the service map, every incident with its evidence, the Chaos Lab and how the detector and the agent were graded.',
    repo: 'dashboard',
    x: 215,
    y: 520,
  },
  {
    id: 'telemetry',
    label: 'Telemetry',
    plane: 'control',
    status: 'built',
    summary: 'Every request leaves logs, metrics and traces: OpenTelemetry collects them into Prometheus, Loki and Jaeger, shown in Grafana. It is also what the agent’s tool servers read.',
    repo: 'deploy/helm/monitoring',
    x: 1180,
    y: 520,
  },
  {
    id: 'detector',
    label: 'Anomaly detector',
    plane: 'control',
    status: 'built',
    summary:
      'A PyTorch LSTM autoencoder that learned what normal looks like and raises an alarm when the shop stops looking like it, with no hand-tuned thresholds.',
    repo: 'ml/anomaly-detector',
    x: 960,
    y: 520,
  },
  {
    id: 'agent',
    label: 'Agent (LangGraph)',
    plane: 'control',
    status: 'built',
    summary:
      'Investigates an alarm: builds the service dependency graph, asks five specialists (logs, metrics, traces, changes, Kubernetes), forms and checks root-cause hypotheses, and keeps the incident history that this dashboard reads over GraphQL (cached in its own Redis).',
    repo: 'agent',
    x: 665,
    y: 520,
  },
  {
    id: 'tools',
    label: 'MCP tool servers',
    plane: 'control',
    status: 'built',
    summary: 'Five small read-only servers the agent uses as tools: Prometheus, Loki, Jaeger, GitHub and Kubernetes. They can look, not touch.',
    repo: 'agent/mcp_servers',
    x: 665,
    y: 650,
  },
  {
    id: 'chaos',
    label: 'Chaos Lab',
    plane: 'control',
    status: 'built',
    summary:
      'Twelve repeatable faults with a known root cause (a crash loop, a bad deploy, a slow query…): what the detector and the agent are graded against. Its small service, the Chaos API, lets a logged-in visitor start one of the eight public ones: one at a time, and it always takes the fault out again. It runs only on the CI cluster (ADR 0018, ADR 0040).',
    repo: 'chaos',
    x: 430,
    y: 520,
  },
  {
    id: 'executor',
    label: 'Approval + executor',
    plane: 'control',
    status: 'built',
    summary:
      'Rules turn the diagnosis into one plan (roll back, restart, scale, or a tested pull request) with a risk score. Nothing runs until an admin approves it. Then the executor carries it out: a separate pod, and the only one with the right to change the shop.',
    repo: 'agent/executor',
    x: 960,
    y: 650,
  },
  {
    id: 'memory',
    label: 'Incident memory',
    plane: 'control',
    status: 'built',
    summary:
      'Past incidents and the runbooks, stored with embeddings (pgvector). The agent is shown the most similar ones as background, never as proof. A faster diagnosis of repeat incidents has not been shown.',
    repo: 'agent/app/memory.py',
    x: 430,
    y: 650,
  },
  {
    id: 'argocd',
    label: 'Argo CD (GitOps)',
    plane: 'control',
    status: 'built',
    summary:
      "Deploys the shop's services and the Command Center from Git on the CI cluster, so a merged change reaches it with no manual step. The databases, Kafka and the rest are still installed by scripts.",
    repo: 'deploy/argocd',
    x: 215,
    y: 650,
  },
]

export const FLOWS: Flow[] = [
  { from: 'visitors', to: 'traefik', label: 'HTTP' },
  { from: 'traefik', to: 'gateway' },
  { from: 'gateway', to: 'shop-services', label: 'routes' },
  { from: 'gateway', to: 'redis', label: 'rate limit' },
  { from: 'inventory', to: 'redis', label: 'cache' },
  { from: 'shop-services', to: 'kafka', label: 'events' },
  { from: 'shop-services', to: 'postgres', label: 'database each' },
  { from: 'data-plane', to: 'telemetry', label: 'logs, metrics, traces' },
  { from: 'telemetry', to: 'detector' },
  { from: 'detector', to: 'kafka', label: 'AnomalyDetected' },
  { from: 'kafka', to: 'agent', label: 'alarms' },
  { from: 'agent', to: 'tools', label: 'MCP, read-only' },
  { from: 'dashboard', to: 'gateway', label: 'GraphQL, login' },
  { from: 'gateway', to: 'agent', label: 'GraphQL, REST' },
  { from: 'gateway', to: 'chaos', label: 'Break it yourself' },
  { from: 'chaos', to: 'data-plane', label: 'injects faults' },
  { from: 'agent', to: 'executor' },
  { from: 'agent', to: 'memory' },
]

// ── helpers (tested) ────────────────────────────────────────────────────────────────────────────────────────────

// A link to a path in the repository (the main branch)
export const repoUrl = (path?: string): string => (path ? `${REPO_URL}/tree/main/${path}` : REPO_URL)

export const partById = (id: string): Part | undefined => PARTS.find((part) => part.id === id)

// Where an arrow's end is: the middle of a part or of a frame
const centreOf = (id: string): { x: number; y: number } | undefined => {
  const part = partById(id)
  if (part) return { x: part.x + PART_WIDTH / 2, y: part.y + PART_HEIGHT / 2 }
  const frame = FRAMES.find((f) => f.id === id)
  return frame ? { x: frame.x + frame.width / 2, y: frame.y + frame.height / 2 } : undefined
}

export type Side = 'l' | 'r' | 't' | 'b'

// Which side of each box an arrow leaves from and arrives at: facing each other, along the longer distance. `via`
// sends it round one side instead (so it doesn't run through the boxes between two in the same column).
export function sidesFor(flow: Flow): { source: Side; target: Side } {
  if (flow.via) {
    const side = flow.via === 'left' ? 'l' : 'r'
    return { source: side, target: side }
  }
  const from = centreOf(flow.from)
  const to = centreOf(flow.to)
  if (!from || !to) return { source: 'r', target: 'l' }
  const dx = to.x - from.x
  const dy = to.y - from.y
  // A plane is so wide that its centre says nothing about which side faces the other end: arrows to or from one
  // always leave and arrive on top / bottom
  const wide = flow.from.endsWith('-plane') || flow.to.endsWith('-plane')
  if (!wide && Math.abs(dx) >= Math.abs(dy)) return dx >= 0 ? { source: 'r', target: 'l' } : { source: 'l', target: 'r' }
  return dy >= 0 ? { source: 'b', target: 't' } : { source: 't', target: 'b' }
}

// The names an id stands for in FLOWS: the part itself and the frames it is in (its plane, its group)
const namesFor = (id: string): Set<string> => {
  const part = partById(id)
  const frames = part ? [part.plane === 'outside' ? '' : `${part.plane}-plane`, part.frame ?? ''] : []
  return new Set([id, ...frames.filter((f) => f !== '')])
}

// Does an arrow touch the selected part (or the plane it is in)? Those stay bright; the rest fade, so one part's
// conversations can be followed in a busy picture. Nothing selected: every arrow counts.
export function touches(selected: string | null, flow: Pick<Flow, 'from' | 'to'>): boolean {
  if (selected === null) return true
  const names = namesFor(selected)
  return names.has(flow.from) || names.has(flow.to)
}

// Whom a part talks to and who talks to it, in words (for the details panel). Arrows to or from a whole plane count
// for each part inside it.
export function connectionsOf(id: string): { to: Flow[]; from: Flow[] } {
  const names = namesFor(id)
  return {
    to: FLOWS.filter((flow) => names.has(flow.from)),
    from: FLOWS.filter((flow) => names.has(flow.to)),
  }
}

export const nameOf = (id: string): string => partById(id)?.label ?? FRAMES.find((frame) => frame.id === id)?.label ?? id
