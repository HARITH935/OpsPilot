import { ConnectionMode, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { memo } from 'react'
import { blastMap, blastWords, type BlastRole } from '../lib/blastRadius'
import { arrowSides } from '../lib/health'
import type { HealthSnapshot } from '../types/health'

type BlastNode = Node<{ name: string; role: BlastRole }, 'blast'>

// Colour is never the only signal: each box also says what it is
const ROLE_WORDS: Record<BlastRole, string> = { alarmed: 'alarmed first', affected: 'can be hit too', spared: 'out of reach' }
const ROLE_STYLE: Record<BlastRole, string> = {
  alarmed: 'border-rose-400 bg-rose-950 text-rose-100',
  affected: 'border-amber-400 bg-amber-950 text-amber-100',
  spared: 'border-dashed border-slate-600 bg-slate-900 text-slate-400',
}

const SIDES = { l: Position.Left, r: Position.Right, t: Position.Top, b: Position.Bottom }
const HIDDEN_DOT = { opacity: 0, width: 4, height: 4, border: 'none' } // arrows attach here; the dot itself isn't drawn

function BlastBox({ data }: NodeProps<BlastNode>) {
  return (
    <div className={`w-[190px] rounded-lg border-2 px-3 py-2.5 text-left ${ROLE_STYLE[data.role]}`}>
      <div className="text-sm font-semibold">{data.name}</div>
      <div className="mt-0.5 text-xs">{ROLE_WORDS[data.role]}</div>
      {Object.entries(SIDES).map(([id, position]) => (
        <Handle key={id} id={id} type="source" position={position} style={HIDDEN_DOT} />
      ))}
    </div>
  )
}

const nodeTypes = { blast: BlastBox } // outside the component: React Flow wants the same object every render

type RoutedEdge = Edge & { pathOptions?: { offset?: number; borderRadius?: number } }

interface Props {
  service: string
  radius: string[]
  snapshot: HealthSnapshot
}

// The incident's page asks again every 5 seconds and gets a new list each time. React Flow hides boxes it is given anew
// until it has measured them, so drawing the same map again would make it blink.
const sameMap = (a: Props, b: Props): boolean =>
  a.service === b.service && a.snapshot === b.snapshot && a.radius.join() === b.radius.join()

// How far a failure can reach, on the same map as the Overview's: who alarmed first, who can be hit too, who can't
export const BlastRadiusMap = memo(function BlastRadiusMap({ service, radius, snapshot }: Props) {
  const { boxes, arrows } = blastMap(
    service,
    radius,
    snapshot.services.map((s) => s.name),
    snapshot.links,
  )
  const where = new Map(boxes.map((b) => [b.name, b]))
  const nodes: BlastNode[] = boxes.map(({ name, role, x, y }) => ({
    id: name,
    type: 'blast',
    position: { x, y },
    draggable: false,
    data: { name, role },
  }))
  const edges: RoutedEdge[] = arrows.map(({ from, to, both, inside }) => {
    const a = where.get(from)
    const b = where.get(to)
    const sides = a && b ? arrowSides(a, b) : null
    const colour = inside ? '#fbbf24' : 'var(--color-slate-600)'
    const tip = { type: MarkerType.ArrowClosed, color: colour }
    return {
      id: `${from}->${to}`,
      source: from,
      target: to,
      ...(sides?.round ? { type: 'smoothstep' as const, pathOptions: { offset: 40, borderRadius: 12 } } : {}),
      sourceHandle: sides?.source,
      targetHandle: sides?.target,
      markerEnd: tip,
      markerStart: both ? tip : undefined,
      style: { stroke: colour, strokeWidth: inside ? 2 : 1 },
    }
  })
  return (
    <figure className="mt-3">
      <div className="h-[320px] overflow-hidden rounded-lg border border-slate-800 bg-slate-950" role="img" aria-label={blastWords(service, radius)}>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          connectionMode={ConnectionMode.Loose} // arrows between "source" points on both ends
          style={{ colorScheme: 'dark' }}
          fitView
          // A picture, not a canvas: scrolling the page over it scrolls the page
          panOnDrag={false}
          zoomOnScroll={false}
          zoomOnPinch={false}
          zoomOnDoubleClick={false}
          preventScrolling={false}
          nodesConnectable={false}
          nodesFocusable={false}
          edgesFocusable={false}
          elementsSelectable={false}
          proOptions={{ hideAttribution: true }}
        />
      </div>
      <figcaption className="mt-2 text-xs text-slate-500">
        An arrow points from the caller to the service it calls, so trouble travels against the arrows.{' '}
        {snapshot.provenance.kind === 'live'
          ? 'Who calls whom: the last 15 minutes.'
          : 'Who calls whom is the recorded service map of the Overview page.'}
      </figcaption>
    </figure>
  )
}, sameMap)
