import {
  Background,
  ConnectionMode,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { layout, mergeLinks, statusOf } from '../lib/health'
import type { HealthSnapshot, HealthStatus } from '../types/health'
import { STATUS_COLOURS, STATUS_WORDS } from './status'

type ServiceNode = Node<{ name: string; status: HealthStatus; rps: number | null }, 'service'>

// A box with a connection point on each side, so an arrow can leave from the side that faces its target
function ServiceBox({ data }: NodeProps<ServiceNode>) {
  const colour = STATUS_COLOURS[data.status]
  const dot = { background: colour.border, width: 6, height: 6, border: 'none' }
  return (
    <div style={{ background: colour.fill, border: `2px solid ${colour.border}`, color: colour.text }} className="w-[190px] rounded-lg px-3 py-2.5 text-left">
      <div className="text-sm font-semibold">{data.name}</div>
      <div className="mt-0.5 text-xs">
        {STATUS_WORDS[data.status]} · {data.rps === null ? 'no traffic data' : `${data.rps.toFixed(1)} req/s`}
      </div>
      <Handle id="l" type="source" position={Position.Left} style={dot} />
      <Handle id="r" type="source" position={Position.Right} style={dot} />
      <Handle id="t" type="source" position={Position.Top} style={dot} />
      <Handle id="b" type="source" position={Position.Bottom} style={dot} />
    </div>
  )
}

// A smoothstep edge takes these route options (the generic Edge type doesn't list them)
type RoutedEdge = Edge & { pathOptions?: { offset?: number; borderRadius?: number } }

const nodeTypes = { service: ServiceBox } // outside the component: React Flow wants the same object every render

// The service map: one box per service, coloured by its health; one arrow per pair of services that call each other
// in the last 15 minutes (a double arrow when they call each other, as the saga's services do), labelled with the calls.
export function ServiceMap({ snapshot }: { snapshot: HealthSnapshot }) {
  const placed = layout(
    snapshot.services.map((s) => s.name),
    snapshot.links,
    'api-gateway',
  )
  const where = new Map(placed.map((p) => [p.name, p]))
  const nodes: ServiceNode[] = snapshot.services.map((service) => ({
    id: service.name,
    type: 'service',
    position: { x: where.get(service.name)?.x ?? 0, y: where.get(service.name)?.y ?? 0 },
    draggable: false,
    data: { name: service.name, status: statusOf(service), rps: service.requestsPerSecond },
  }))

  const arrow = { type: MarkerType.ArrowClosed, color: '#94a3b8' }
  const edges: RoutedEdge[] = mergeLinks(snapshot.links, placed).map((link) => {
    const from = where.get(link.from)
    const to = where.get(link.to)
    const sameColumn = from !== undefined && to !== undefined && from.x === to.x
    const neighbours = sameColumn && Math.abs(from.y - to.y) <= 130 // one row apart: top to bottom; further: round the side
    return {
      id: `${link.from}->${link.to}`,
      source: link.from,
      target: link.to,
      // An arrow between boxes that are not next to each other in a column goes round the side, far enough out
      // that its label isn't hidden behind the box in between
      ...(sameColumn && !neighbours ? { type: 'smoothstep' as const, pathOptions: { offset: 70, borderRadius: 12 } } : {}),
      sourceHandle: !sameColumn ? 'r' : neighbours ? 'b' : 'r',
      targetHandle: !sameColumn ? 'l' : neighbours ? 't' : 'r',
      label: `${link.calls.toLocaleString('en')} ${link.calls === 1 ? 'call' : 'calls'}`,
      markerEnd: arrow,
      markerStart: link.both ? arrow : undefined,
      style: { stroke: '#64748b', strokeWidth: 1.5 },
      labelStyle: { fill: '#cbd5e1', fontSize: 11 },
      labelBgStyle: { fill: '#0f172a' },
      labelBgPadding: [4, 2],
    }
  })

  return (
    <figure>
      <div className="h-[460px] overflow-hidden rounded-lg border border-slate-800 bg-slate-950" role="img" aria-label="Service map">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          connectionMode={ConnectionMode.Loose} // arrows between "source" points on both ends
          style={{ colorScheme: 'dark' }} // this React Flow themes itself with CSS light-dark(): the colour scheme picks dark
          fitView
          nodesConnectable={false}
          elementsSelectable={false}
          proOptions={{ hideAttribution: true }}
        >
          <Background color="#1e293b" />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      <figcaption className="mt-2 text-xs text-slate-500">
        An arrow points from the caller to the service it calls; a double arrow means each calls the other (the saga&rsquo;s
        events go both ways). The number is the calls in the last 15 minutes, both ways added up.
      </figcaption>
    </figure>
  )
}
