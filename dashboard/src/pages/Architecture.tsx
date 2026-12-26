import { useState } from 'react'
import { ArchitectureDiagram } from '../components/ArchitectureDiagram'
import { PARTS, PLANES, connectionsOf, nameOf, partById, repoUrl, type Flow, type Plane } from '../lib/architecture'

const GROUPS: { plane: Plane; title: string }[] = [
  { plane: 'outside', title: 'Outside' },
  { plane: 'data', title: PLANES[0]?.label ?? 'Data plane' },
  { plane: 'control', title: PLANES[1]?.label ?? 'Control plane' },
]

function Status({ id }: { id: string }) {
  const part = partById(id)
  if (!part) return null
  return part.status === 'built' ? (
    <span className="rounded bg-emerald-950 px-1.5 py-0.5 text-xs text-emerald-300">Built</span>
  ) : (
    <span className="rounded border border-dashed border-slate-500 px-1.5 py-0.5 text-xs text-slate-300">
      Planned · {part.phase}
    </span>
  )
}

function Conversations({ title, flows, pick }: { title: string; flows: Flow[]; pick: (flow: Flow) => string }) {
  if (flows.length === 0) return null
  return (
    <div>
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</h3>
      <ul className="mt-1 space-y-0.5 text-sm text-slate-300">
        {flows.map((flow) => (
          <li key={`${flow.from}->${flow.to}`}>
            {nameOf(pick(flow))}
            {flow.label ? <span className="text-slate-500"> · {flow.label}</span> : null}
          </li>
        ))}
      </ul>
    </div>
  )
}

function Details({ id }: { id: string | null }) {
  const part = id === null ? undefined : partById(id)
  if (!part) {
    return (
      <p className="rounded-lg border border-dashed border-slate-700 p-4 text-sm text-slate-400">
        Select a part of the diagram, or one in the list below, to see what it does and where its code is.
      </p>
    )
  }
  const { to, from } = connectionsOf(part.id)
  return (
    <section aria-live="polite" className="rounded-lg border border-slate-800 bg-slate-900 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold text-white">{part.label}</h2>
        <Status id={part.id} />
      </div>
      <p className="mt-2 max-w-3xl text-slate-300">{part.summary}</p>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <Conversations title="Calls / sends to" flows={to} pick={(flow) => flow.to} />
        <Conversations title="Called / received from" flows={from} pick={(flow) => flow.from} />
      </div>
      <p className="mt-4 text-sm">
        {part.repo ? (
          <a className="text-sky-400 underline hover:text-sky-300" href={repoUrl(part.repo)} target="_blank" rel="noreferrer">
            Code: {part.repo}
          </a>
        ) : (
          <span className="text-slate-500">No code yet: planned for {part.phase}.</span>
        )}
      </p>
    </section>
  )
}

// The Architecture page (step 12.8): the system diagram of Part B1, honest about what is built and what is planned,
// with the same parts as a list (the picture's text alternative and a keyboard-friendly way to pick one).
export function Architecture() {
  const [selected, setSelected] = useState<string | null>(null)
  const built = PARTS.filter((part) => part.status === 'built').length
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white">Architecture</h1>
        <p className="mt-2 max-w-3xl text-slate-400">
          Two planes: the <strong className="text-slate-200">data plane</strong> is the demo shop that is being watched; the{' '}
          <strong className="text-slate-200">control plane</strong> watches it, diagnoses what goes wrong and fixes it once
          a human approves.{' '}
          {built === PARTS.length
            ? `All ${String(PARTS.length)} parts shown here are built.`
            : `${String(built)} of ${String(PARTS.length)} parts are built; the rest are marked with the phase that builds them.`}
        </p>
        <p className="mt-2 max-w-3xl text-sm text-slate-500">
          This is a design that is proven on a Kubernetes cluster in CI on every push, not a production system running 24/7 (
          <a
            className="underline hover:text-slate-300"
            href={repoUrl('docs/adr/0016-publish-without-a-cloud-vm.md')}
            target="_blank"
            rel="noreferrer"
          >
            why
          </a>
          ).
        </p>
      </div>

      <ArchitectureDiagram selected={selected} onSelect={setSelected} />
      <Details id={selected} />

      <section aria-labelledby="parts-heading">
        <h2 id="parts-heading" className="text-lg font-semibold text-white">
          All parts
        </h2>
        <div className="mt-3 grid gap-6 md:grid-cols-3">
          {GROUPS.map(({ plane, title }) => (
            <div key={plane}>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</h3>
              <ul className="mt-2 space-y-1">
                {PARTS.filter((part) => part.plane === plane).map((part) => (
                  <li key={part.id}>
                    <button
                      type="button"
                      onClick={() => {
                        setSelected(part.id)
                      }}
                      aria-pressed={selected === part.id}
                      className={`flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-slate-800 ${
                        selected === part.id ? 'bg-slate-800 text-white' : 'text-slate-300'
                      }`}
                    >
                      <span>{part.label}</span>
                      <Status id={part.id} />
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
