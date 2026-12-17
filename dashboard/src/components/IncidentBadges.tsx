import { STATUS_WORDS } from '../lib/incidents'
import type { IncidentStatus, Severity } from '../types/incidents'

// Colour is never the only signal: each badge also writes its words.
const SEVERITY_STYLE: Record<Severity, string> = {
  SEV1: 'border-rose-400/60 bg-rose-400/10 text-rose-200',
  SEV2: 'border-amber-400/60 bg-amber-400/10 text-amber-200',
  SEV3: 'border-sky-400/60 bg-sky-400/10 text-sky-200',
}

const STATUS_STYLE: Record<IncidentStatus, string> = {
  open: 'text-slate-300',
  investigating: 'text-sky-300',
  diagnosed: 'text-emerald-300',
  escalated: 'text-amber-300',
  resolved: 'text-emerald-300',
}

export function SeverityBadge({ severity }: { severity: Severity | null }) {
  if (severity === null) {
    return <span className="rounded border border-slate-600 px-1.5 py-0.5 text-xs text-slate-400" title="Triage has not run yet">not triaged</span>
  }
  return <span className={`rounded border px-1.5 py-0.5 text-xs font-semibold ${SEVERITY_STYLE[severity]}`}>{severity}</span>
}

export function StatusText({ status }: { status: IncidentStatus }) {
  return <span className={STATUS_STYLE[status]}>{STATUS_WORDS[status]}</span>
}
