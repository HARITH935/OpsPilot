import { useMemo, useState } from 'react'
import { decisionMode, planStateSource, sendDecision, type Approval, type DecisionMode, type Verb } from '../lib/decision'
import { useSource } from '../lib/useSource'
import type { Viewer } from '../types/auth'
import type { RemediationPlan } from '../types/incidents'

// A recording can't be answered, but it remembers the answer: say what happened, then that nothing can be pressed here
function recordedNote(approval: Approval | null, recovered: boolean | null): string {
  const history =
    approval === 'rejected'
      ? 'Recorded: an admin rejected this plan; nothing was carried out.'
      : approval === 'approved'
        ? recovered === true
          ? 'Recorded: an admin approved this plan, the executor carried it out, and the shop recovered.'
          : recovered === false
            ? 'Recorded: an admin approved this plan and it was carried out, but the shop did not recover.'
            : 'Recorded: an admin approved this plan; no recovery verdict was kept.'
        : null
  const only = 'This is a recording: there is nothing real to approve here. Approving works on a live incident.'
  return history === null ? only : `${history} (A recording: nothing can be approved here.)`
}

// What a person is told when the buttons are off: always the reason, never just a greyed button
export function noteFor(mode: DecisionMode): string {
  switch (mode.kind) {
    case 'no-plan':
      return 'Nothing to approve: the agent has made no remediation plan for this incident.'
    case 'recording':
      return recordedNote(mode.approval, mode.recovered)
    case 'loading':
      return 'Reading whether the plan is waiting for an answer…'
    case 'unreadable':
      return `Could not read the plan's state: ${mode.message}`
    case 'no-answer-needed':
      return 'This plan needs no answer: it takes no action.'
    case 'decided':
      return mode.approval === 'approved'
        ? 'Approved. The executor carries the plan out within its next 15-second check.'
        : 'Rejected. Nothing is carried out.'
    case 'locked':
      switch (mode.reason) {
        case 'checking':
          return 'Checking who you are…'
        case 'unknown':
          return 'The gateway could not say who you are, so no answer is offered. Reload the page.'
        case 'login':
          return 'Only an admin can approve, after logging in.'
        case 'not-admin':
          return 'You are logged in, but only an admin can approve or reject.'
      }
      break
    case 'plan-moved':
      return 'The agent has a newer plan than the one on this page. Waiting for the page to catch up…'
    case 'ready':
      return 'Approving lets the executor carry this plan out. Rejecting records your no: nothing is carried out.'
  }
  return ''
}

const buttonOn = 'rounded border px-3 py-1 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400'
const buttonOff = 'rounded border border-slate-700 px-3 py-1 text-sm text-slate-500'

export interface PanelProps {
  mode: DecisionMode
  busy: Verb | null // an answer is on its way
  result: { ok: boolean; text: string } | null // what the last answer got
  onDecide: (verb: Verb, planId: string) => void
}

// Draws one DecisionMode. The enabled buttons exist only in `ready` (an admin, a live plan still waiting, and the plan
// on the page is the plan the agent holds); the gateway and the agent check again, a button is never the security.
export function DecisionPanel({ mode, busy, result, onDecide }: PanelProps) {
  const ready = mode.kind === 'ready' ? mode : null
  const sending = busy !== null
  return (
    <div className="mt-3">
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          disabled={!ready || sending}
          onClick={() => {
            if (ready) onDecide('approve', ready.planId)
          }}
          className={ready && !sending ? `${buttonOn} border-emerald-400/60 text-emerald-200 hover:bg-emerald-400/10` : buttonOff}
        >
          {busy === 'approve' ? 'Approving…' : 'Approve'}
        </button>
        <button
          type="button"
          disabled={!ready || sending}
          onClick={() => {
            if (ready) onDecide('reject', ready.planId)
          }}
          className={ready && !sending ? `${buttonOn} border-rose-400/60 text-rose-200 hover:bg-rose-400/10` : buttonOff}
        >
          {busy === 'reject' ? 'Rejecting…' : 'Reject'}
        </button>
        <span className="text-xs text-slate-400">{noteFor(mode)}</span>
      </div>
      {result && (
        <p
          role={result.ok ? 'status' : 'alert'}
          className={`mt-2 rounded border px-3 py-2 text-sm ${result.ok ? 'border-emerald-400/30 text-emerald-200' : 'border-rose-400/30 bg-rose-400/10 text-rose-200'}`}
        >
          {result.text}
        </p>
      )}
    </div>
  )
}

// The live incident's panel: reads the plan's id and state every 5 s, sends the answer, says what came of it
export function LiveDecision({ incidentId, plan, viewer }: { incidentId: string; plan: RemediationPlan | null; viewer: Viewer }) {
  const source = useMemo(() => planStateSource(incidentId), [incidentId])
  const state = useSource(source)
  const [busy, setBusy] = useState<Verb | null>(null)
  const [result, setResult] = useState<PanelProps['result']>(null)

  const onDecide = (verb: Verb, planId: string) => {
    setBusy(verb)
    setResult(null)
    void sendDecision(incidentId, verb, planId, document.cookie).then((answer) => {
      setBusy(null)
      setResult(
        answer.ok
          ? { ok: true, text: answer.approval === 'approved' ? 'Approved. The agent has your answer.' : 'Rejected. The agent has your answer.' }
          : { ok: false, text: answer.message },
      )
    })
  }

  return <DecisionPanel mode={decisionMode({ plan, live: true, state, viewer })} busy={busy} result={result} onDecide={onDecide} />
}
