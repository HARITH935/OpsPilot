import { useMemo } from 'react'
import { BlastRadiusMap } from '../components/BlastRadiusMap'
import { DecisionPanel, LiveDecision } from '../components/DecisionPanel'
import { Provenance } from '../components/Provenance'
import { SeverityBadge, StatusText } from '../components/IncidentBadges'
import { blastWords } from '../lib/blastRadius'
import { decisionMode } from '../lib/decision'
import type { HealthSource } from '../lib/healthSource'
import {
  alternatives,
  incidentProvenance,
  confidencePercent,
  groupBySource,
  resolveCitations,
  SOURCE_WORDS,
  stepLabel,
  type IncidentViewSource,
} from '../lib/incidentDetail'
import { formatDuration, formatTime } from '../lib/incidents'
import { useSource } from '../lib/useSource'
import type { Viewer } from '../types/auth'
import type { Evidence, Hypothesis, IncidentDetail as Incident } from '../types/incidents'

const card = 'rounded-lg border border-slate-800 bg-slate-900 p-4'
const heading = 'text-sm font-semibold uppercase tracking-wide text-slate-400'

// The bar and the number: confidence is never colour alone
function Confidence({ value }: { value: number }) {
  return (
    <div className="flex items-center gap-2">
      <div
        role="meter"
        aria-label="Confidence"
        aria-valuemin={0}
        aria-valuemax={1}
        aria-valuenow={value}
        className="h-2 w-32 overflow-hidden rounded bg-slate-800"
      >
        <div className="h-full bg-emerald-400" style={{ width: `${String(Math.round(value * 100))}%` }} />
      </div>
      <span className="text-sm text-slate-200">{confidencePercent(value)}</span>
    </div>
  )
}

// One piece of evidence: what was found, and the exact query that found it
function EvidenceItem({ evidence }: { evidence: Evidence }) {
  return (
    <div className="text-sm">
      <p className="text-slate-200">{evidence.summary}</p>
      <p className="mt-1 break-all font-mono text-xs text-slate-500">{evidence.query}</p>
    </div>
  )
}

// A citation is a claim that evidence supports (or contradicts) a hypothesis: open it to read that evidence
function Citations({ label, refs, evidence }: { label: string; refs: string[]; evidence: Evidence[] }) {
  if (refs.length === 0) return null
  return (
    <div className="mt-2">
      <p className="text-xs font-medium text-slate-400">
        {label} ({refs.length})
      </p>
      <ul className="mt-1 space-y-1">
        {resolveCitations(refs, evidence).map(({ ref, evidence: found }) => (
          <li key={ref}>
            {found ? (
              <details className="rounded border border-slate-800 px-2 py-1">
                <summary className="cursor-pointer text-xs text-slate-300">
                  <span className="font-mono">{ref}</span> · {SOURCE_WORDS[found.source]}
                </summary>
                <div className="mt-2">
                  <EvidenceItem evidence={found} />
                </div>
              </details>
            ) : (
              <p className="rounded border border-rose-400/30 px-2 py-1 text-xs text-rose-200">
                <span className="font-mono">{ref}</span> · cited, but no such evidence was found
              </p>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}

function HypothesisCard({ hypothesis, evidence, chosen }: { hypothesis: Hypothesis; evidence: Evidence[]; chosen: boolean }) {
  return (
    <li className={`rounded-lg border p-4 ${chosen ? 'border-emerald-400/50 bg-emerald-400/5' : 'border-slate-800 bg-slate-900'}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {chosen && <span className="rounded bg-emerald-400/20 px-1.5 py-0.5 text-xs font-semibold text-emerald-200">Root cause</span>}
        <span className="font-medium text-white">{hypothesis.rootService}</span>
        <span className="text-xs text-slate-400">{hypothesis.category}</span>
        <span className="ml-auto">
          <Confidence value={hypothesis.confidence} />
        </span>
      </div>
      <p className="mt-2 text-sm text-slate-200">{hypothesis.statement}</p>
      <Citations label="Supporting evidence" refs={hypothesis.supporting} evidence={evidence} />
      <Citations label="Contradicting evidence" refs={hypothesis.contradicting} evidence={evidence} />
    </li>
  )
}

// What only a recording knows: the injected scenario and the grader's verdict, beside the agent's answer
function Truth({ incident }: { incident: Incident }) {
  const truth = incident.recorded
  if (!truth) return null
  return (
    <section aria-label="What really happened" className="rounded-lg border border-amber-400/30 bg-amber-400/5 p-4 text-sm text-amber-100">
      {truth.scenario === null ? (
        <p>No chaos scenario was running when this alarmed: a false alarm.</p>
      ) : (
        <p>
          Recorded during scenario {truth.scenario} ({truth.scenarioName}): the real cause was <b>{truth.truthService}</b> /{' '}
          {truth.truthCategory}. The agent said{' '}
          <b>{truth.agentService ? `${truth.agentService} / ${truth.agentCategory ?? '?'}` : 'nothing (it escalated)'}</b>.
          {truth.graded && truth.outcome ? ` The grader scored it: ${truth.outcome}.` : ' The grader scored another incident of this scenario.'}
        </p>
      )}
      {truth.run && (
        <p className="mt-2 text-xs text-amber-200/80">
          Recorded in the {truth.run.name} (commit {truth.run.commit}):{' '}
          <a href={truth.run.url} className="underline decoration-dotted hover:text-white" target="_blank" rel="noreferrer">
            the CI run that produced it
          </a>
          .
        </p>
      )}
    </section>
  )
}

// Approve / Reject are the only commands (Phase 10.2). A recording has nothing real to answer, so there they stay off
// and say why; a live incident reads its plan's state from the agent and offers them to an admin only
const noAnswer = (): void => undefined // a panel without a live plan has no button that can be pressed

function Decision({ incident, viewer, live }: { incident: Incident; viewer: Viewer; live: boolean }) {
  return (
    <section aria-label="Remediation" className={card}>
      <h2 className={heading}>Remediation</h2>
      {incident.plan ? (
        <div className="mt-2 text-sm text-slate-200">
          <p>
            <b>{incident.plan.action}</b> on {incident.plan.target} · risk {incident.plan.risk}
          </p>
          <p className="mt-1 text-slate-300">{incident.plan.rationale}</p>
        </div>
      ) : (
        <p className="mt-2 text-sm text-slate-300">No remediation plan for this incident (yet).</p>
      )}
      {live && incident.plan ? (
        <LiveDecision incidentId={incident.id} plan={incident.plan} viewer={viewer} />
      ) : (
        <DecisionPanel
          mode={decisionMode({
            plan: incident.plan,
            live,
            state: { status: 'loading' },
            viewer,
            recorded: { approval: incident.approval, recovered: incident.recovered },
          })}
          busy={null}
          result={null}
          onDecide={noAnswer}
        />
      )}
    </section>
  )
}

// The blast radius on the shop's map. Without a map (nobody could say who calls whom) the names still say it.
function Radius({ incident, health }: { incident: Incident; health: HealthSource }) {
  const once = useMemo(() => ({ load: () => health.load() }), [health]) // one look is enough: the page itself reloads
  const map = useSource(once)
  if (map.status === 'loading') return <p className="mt-2 text-sm text-slate-400">Loading the map…</p>
  if (map.status === 'ready') return <BlastRadiusMap service={incident.service} radius={incident.blastRadius} snapshot={map.data} />
  return <p className="mt-2 text-sm text-slate-200">{blastWords(incident.service, incident.blastRadius)}</p>
}

function Body({ incident, viewer, live, health }: { incident: Incident; viewer: Viewer; live: boolean; health: HealthSource }) {
  const others = alternatives(incident)
  return (
    <>
      <Truth incident={incident} />

      <section aria-label="Summary" className={card}>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <SeverityBadge severity={incident.severity} />
          <span className="text-lg font-medium text-white">{incident.service}</span>
          <span className="text-sm">
            <StatusText status={incident.status} />
          </span>
          <span className="ml-auto text-xs text-slate-400">
            Started {formatTime(incident.startedAt)} · time to recover: {formatDuration(incident.mttrSeconds)}
          </span>
        </div>
        <p className="mt-3 text-sm text-slate-200">{incident.rootCauseSummary ?? 'The agent has named no root cause (yet).'}</p>
      </section>

      <section aria-label="Hypotheses">
        <h2 className={heading}>Hypotheses</h2>
        {incident.hypotheses.length === 0 ? (
          <p className="mt-2 text-sm text-slate-400">The agent has formed none yet.</p>
        ) : (
          <ul className="mt-2 space-y-3">
            {incident.rootCause && <HypothesisCard hypothesis={incident.rootCause} evidence={incident.evidence} chosen />}
            {others.map((h) => (
              <HypothesisCard key={h.id} hypothesis={h} evidence={incident.evidence} chosen={false} />
            ))}
          </ul>
        )}
      </section>

      <section aria-label="Blast radius" className={card}>
        <h2 className={heading}>Blast radius</h2>
        {incident.blastRadius.length === 0 ? (
          <p className="mt-2 text-sm text-slate-400">Not worked out yet.</p>
        ) : (
          <>
            <p className="mt-1 text-xs text-slate-400">
              How far this can reach: the services that alarmed and every service that depends on one of them, found by walking the
              call graph.
            </p>
            <Radius incident={incident} health={health} />
          </>
        )}
      </section>

      <Decision incident={incident} viewer={viewer} live={live} />

      {incident.postmortem && (
        <section aria-label="Postmortem" className={card}>
          <h2 className={heading}>Postmortem</h2>
          <p className="mt-1 text-xs text-slate-400">Written by the agent once the recovery check had its verdict; plain text of its markdown.</p>
          <pre className="mt-3 whitespace-pre-wrap break-words font-mono text-xs text-slate-200">{incident.postmortem}</pre>
        </section>
      )}

      <section aria-label="Evidence">
        <h2 className={heading}>Evidence ({incident.evidence.length})</h2>
        {incident.evidence.length === 0 ? (
          <p className="mt-2 text-sm text-slate-400">None collected yet.</p>
        ) : (
          <div className="mt-2 space-y-3">
            {groupBySource(incident.evidence).map(({ source, items }) => (
              <details key={source} className={card}>
                <summary className="cursor-pointer text-sm font-medium text-slate-200">
                  {SOURCE_WORDS[source]} ({items.length})
                </summary>
                <ul className="mt-3 space-y-3">
                  {items.map((e) => (
                    <li key={e.dataRef} className="border-t border-slate-800 pt-3 first:border-0 first:pt-0">
                      <p className="font-mono text-xs text-slate-500">{e.dataRef}</p>
                      <EvidenceItem evidence={e} />
                    </li>
                  ))}
                </ul>
              </details>
            ))}
          </div>
        )}
      </section>

      <section aria-label="Timeline">
        <h2 className={heading}>Timeline</h2>
        <ol className="mt-2 space-y-2 border-l border-slate-700 pl-4">
          {incident.timeline.map((t, i) => (
            <li key={`${t.at}-${String(i)}`} className="text-sm">
              <p className="text-xs text-slate-500">
                {formatTime(t.at)} · {stepLabel(t.step)}
              </p>
              <p className="text-slate-200">{t.summary}</p>
            </li>
          ))}
        </ol>
      </section>
    </>
  )
}

export function IncidentDetail({ source, viewer, health }: { source: IncidentViewSource; viewer: Viewer; health: HealthSource }) {
  const state = useSource(source)
  return (
    <div>
      <a href="#/incidents" className="text-sm text-slate-400 underline decoration-dotted hover:text-white">
        ← All incidents
      </a>
      <h1 className="mt-3 text-2xl font-semibold text-white">Incident</h1>
      <div className="mt-6 space-y-6">
        {state.status === 'loading' && <p className="text-slate-400">Loading…</p>}
        {state.status === 'error' && (
          <p role="alert" className="rounded-lg border border-rose-400/30 bg-rose-400/10 px-4 py-3 text-rose-200">
            This incident could not be loaded: {state.message}
          </p>
        )}
        {state.status === 'ready' && (
          <>
            <Provenance provenance={incidentProvenance(state.data.provenance, state.data.incident)} />
            <Body incident={state.data.incident} viewer={viewer} live={state.data.provenance.kind === 'live'} health={health} />
          </>
        )}
      </div>
    </div>
  )
}
