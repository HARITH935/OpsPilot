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
import {
  FLOWS,
  PARTS,
  PART_HEIGHT,
  PART_WIDTH,
  FRAMES,
  GROUPS,
  partById,
  sidesFor,
  touches,
  type Part,
  type FrameBox,
  type Side,
} from '../lib/architecture'

type PartNode = Node<{ part: Part; selected: boolean; dimmed: boolean }, 'part'>
type PlaneNode = Node<{ plane: FrameBox; group: boolean }, 'plane'>

const POSITION: Record<Side, Position> = { l: Position.Left, r: Position.Right, t: Position.Top, b: Position.Bottom }
const SIDES: Side[] = ['l', 'r', 't', 'b']
const HIDDEN_DOT = { opacity: 0, width: 4, height: 4, border: 'none' } // arrows attach here; the dot itself isn't drawn

// A box with a connection point on each side. Built = solid green border; planned = dashed grey, with its phase in
// words (colour and dash are never the only signal).
function PartBox({ data }: NodeProps<PartNode>) {
  const { part, selected, dimmed } = data
  const built = part.status === 'built'
  return (
    <div
      style={{ width: PART_WIDTH, height: PART_HEIGHT, opacity: dimmed ? 0.35 : 1 }}
      className={`flex flex-col justify-center rounded-lg border-2 px-3 text-left ${
        built ? 'border-emerald-400 bg-emerald-950 text-emerald-50' : 'border-dashed border-slate-500 bg-slate-900 text-slate-300'
      } ${selected ? 'ring-2 ring-sky-400 ring-offset-2 ring-offset-slate-950' : ''}`}
    >
      <div className="text-sm font-semibold">{part.label}</div>
      <div className="text-xs">{built ? 'Built' : `Planned · ${part.phase ?? ''}`}</div>
      {SIDES.map((side) => (
        <Handle key={side} id={side} type="source" position={POSITION[side]} style={HIDDEN_DOT} />
      ))}
    </div>
  )
}

// The frame round a plane's parts, or round a group inside a plane: a title and a sentence. It can also be an arrow's
// end ("the whole data plane", "all three services").
function PlaneFrame({ data }: NodeProps<PlaneNode>) {
  const { plane, group } = data
  return (
    <div
      style={{ width: plane.width, height: plane.height }}
      className={`flex flex-col rounded-xl border px-4 py-2 ${plane.titleAtBottom ? 'justify-end' : ''} ${
        group ? 'border-dashed border-slate-600 bg-slate-800/40' : 'border-slate-700 bg-slate-900/40'
      }`}
    >
      <div className="text-sm font-semibold uppercase tracking-wide text-slate-300">{plane.label}</div>
      <div className="text-xs text-slate-500">{plane.blurb}</div>
      {SIDES.map((side) => (
        <Handle key={side} id={side} type="source" position={POSITION[side]} style={HIDDEN_DOT} />
      ))}
    </div>
  )
}

const nodeTypes = { part: PartBox, plane: PlaneFrame } // outside the component: React Flow wants the same object every render

type RoutedEdge = Edge & { pathOptions?: { offset?: number; borderRadius?: number } }

export function ArchitectureDiagram({ selected, onSelect }: { selected: string | null; onSelect: (id: string) => void }) {
  const connected = new Set<string>()
  for (const flow of FLOWS) {
    if (selected !== null && touches(selected, flow)) {
      connected.add(flow.from)
      connected.add(flow.to)
    }
  }

  const planes: PlaneNode[] = FRAMES.map((plane) => ({
    id: plane.id,
    type: 'plane',
    position: { x: plane.x, y: plane.y },
    data: { plane, group: GROUPS.some((g) => g.id === plane.id) },
    draggable: false,
    selectable: false,
    focusable: false,
    zIndex: GROUPS.some((g) => g.id === plane.id) ? -1 : -2, // a group's frame lies on its plane's
  }))
  const parts: PartNode[] = PARTS.map((part) => ({
    id: part.id,
    type: 'part',
    position: { x: part.x, y: part.y },
    draggable: false,
    ariaLabel: `${part.label}, ${part.status === 'built' ? 'built' : `planned, ${part.phase ?? ''}`}`,
    data: {
      part,
      selected: part.id === selected,
      dimmed: selected !== null && part.id !== selected && !connected.has(part.id),
    },
  }))

  const edges: RoutedEdge[] = FLOWS.map((flow) => {
    const sides = sidesFor(flow)
    const bright = selected !== null && touches(selected, flow)
    const dim = selected !== null && !bright
    const planned = partById(flow.to)?.status === 'planned'
    const colour = bright ? 'var(--color-sky-400)' : 'var(--color-slate-500)'
    return {
      id: `${flow.from}->${flow.to}`,
      source: flow.from,
      target: flow.to,
      sourceHandle: sides.source,
      targetHandle: sides.target,
      ...(flow.via ? { type: 'smoothstep' as const, pathOptions: { offset: 60, borderRadius: 12 } } : {}),
      label: flow.label,
      markerEnd: { type: MarkerType.ArrowClosed, color: colour },
      style: { stroke: colour, strokeWidth: bright ? 2.5 : 1.5, opacity: dim ? 0.15 : 1, ...(planned ? { strokeDasharray: '6 4' } : {}) },
      labelStyle: { fill: bright ? 'var(--color-sky-100)' : 'var(--color-slate-300)', fontSize: 11, opacity: dim ? 0.2 : 1 },
      labelBgStyle: { fill: 'var(--color-slate-900)' },
      labelBgPadding: [4, 2],
    }
  })

  return (
    <figure>
      <div
        className="h-[720px] overflow-hidden rounded-lg border border-slate-800 bg-slate-950"
        role="group"
        aria-label="System diagram: the same parts are listed below the picture"
      >
        <ReactFlow
          nodes={[...planes, ...parts]}
          edges={edges}
          nodeTypes={nodeTypes}
          connectionMode={ConnectionMode.Loose}
          style={{ colorScheme: 'dark' }} // this React Flow themes itself with CSS light-dark(): the colour scheme picks dark
          fitView
          minZoom={0.3}
          nodesConnectable={false}
          nodesDraggable={false}
          elementsSelectable={false}
          onNodeClick={(_, node) => {
            if (node.type === 'part') onSelect(node.id)
          }}
          proOptions={{ hideAttribution: true }}
        >
          <Background color="var(--color-slate-800)" />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      <figcaption className="mt-2 text-xs text-slate-500">
        An arrow points from the one that calls or sends to the one that receives. Solid green with the word &ldquo;Built&rdquo;
        = it exists in the repository and runs in CI; dashed with a phase = still to be built. Select a part to light up
        its arrows.
      </figcaption>
    </figure>
  )
}
