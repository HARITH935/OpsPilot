import type { Provenance as ProvenanceInfo } from '../types/health'

// ADR 0016: say where the numbers come from, and link a recording to the run that produced it.
export function Provenance({ provenance }: { provenance: ProvenanceInfo }) {
  const when = new Date(provenance.capturedAt).toISOString().replace('T', ' ').slice(0, 16) + ' UTC'
  const recording = provenance.kind === 'recording'
  return (
    <div
      className={`rounded-lg border px-4 py-3 text-sm ${
        recording ? 'border-amber-400/30 bg-amber-400/5 text-amber-100' : 'border-emerald-400/30 bg-emerald-400/5 text-emerald-100'
      }`}
    >
      <p className="font-medium">
        {recording ? 'Recording' : 'Live'} · {when}
        {provenance.commit && <span className="font-normal text-slate-400"> · commit {provenance.commit.slice(0, 7)}</span>}
        {provenance.runUrl && (
          <>
            {' · '}
            <a href={provenance.runUrl} className="underline decoration-dotted hover:text-white" target="_blank" rel="noreferrer">
              the CI run that produced it
            </a>
          </>
        )}
      </p>
      <p className="mt-1 text-slate-300">{provenance.note}</p>
    </div>
  )
}
