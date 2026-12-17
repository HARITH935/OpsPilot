// #/incidents/<id> before step 12.6c: say so, and give the way back (the list rows already link here)
export function IncidentPlaceholder({ id }: { id: string }) {
  return (
    <div>
      <a href="#/incidents" className="text-sm text-slate-400 underline decoration-dotted hover:text-white">
        ← All incidents
      </a>
      <h1 className="mt-3 text-2xl font-semibold text-white">Incident {id.slice(0, 8)}</h1>
      <p className="mt-4 inline-block rounded border border-dashed border-slate-700 px-3 py-1 text-sm text-slate-500">
        The detail page (timeline, hypotheses, evidence) is not built yet - Phase 12, step 12.6c
      </p>
    </div>
  )
}
