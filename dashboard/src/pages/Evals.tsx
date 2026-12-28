import type { ReactNode } from 'react'
import { Provenance } from '../components/Provenance'
import { answerText, formatSeconds, meetsTarget, targetVerdict } from '../lib/evals'
import { useSource } from '../lib/useSource'
import type { Source } from '../lib/useSource'
import type { AgentCell, AgentRun, DetectorSample, EvalsReport, RunRef } from '../types/evals'

// Colour is never the only signal: the outcome's words are always written next to it.
const OUTCOME_STYLE: Record<string, string> = {
  correct: 'text-emerald-300',
  wrong: 'text-rose-300',
  escalated: 'text-amber-300',
  'no alert': 'text-slate-400',
  'not run': 'text-slate-400',
}

const th = 'px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-400'
const td = 'px-3 py-2 align-top text-sm text-slate-200'

function RunLink({ run }: { run: RunRef }) {
  return (
    <>
      <a href={run.url} target="_blank" rel="noreferrer" className="text-sky-300 underline hover:text-sky-200" title={run.commit ? `commit ${run.commit}` : undefined}>
        {run.label} · {run.date}
      </a>
      {run.note !== null && <span className="block max-w-56 text-xs text-slate-400">{run.note}</span>}
    </>
  )
}

function Verdict({ value, target, of }: { value: number; target: number; of: number }) {
  const met = meetsTarget(value, target)
  return (
    <div>
      <p className="text-3xl font-semibold text-white">
        {value} <span className="text-lg font-normal text-slate-400">of {of}</span>
      </p>
      <p className={`mt-1 text-sm ${met ? 'text-emerald-300' : 'text-rose-300'}`}>{targetVerdict(value, target)}</p>
    </div>
  )
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
      <h2 className="text-sm font-medium text-slate-300">{title}</h2>
      <div className="mt-2">{children}</div>
    </section>
  )
}

function Table({ caption, head, children }: { caption: string; head: string[]; children: ReactNode }) {
  return (
    // tabIndex: whoever has no mouse scrolls a wide table with the arrow keys
    <div role="region" aria-label={caption} tabIndex={0} className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-900">
      <table className="min-w-full divide-y divide-slate-800">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {head.map((h) => (
              <th key={h} scope="col" className={th}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800">{children}</tbody>
      </table>
    </div>
  )
}

function DetectorTable({ samples, of }: { samples: DetectorSample[]; of: number }) {
  return (
    <Table
      caption="The anomaly detector against the SLO alert rules, one row per graded run"
      head={['Graded run', 'Model detected', 'Median time to detect', 'First alarm on the root service', 'Alarm before a fault', 'SLO rules detected', 'Rules median']}
    >
      {samples.map((s) => (
        <tr key={s.run.url}>
          <td className={td}>
            <RunLink run={s.run} />
          </td>
          <td className={td}>
            {s.model.detected} of {of}
          </td>
          <td className={td}>{formatSeconds(s.model.medianSeconds)}</td>
          <td className={td}>{s.model.rightService}</td>
          <td className={td}>{s.model.noisyBefore}</td>
          <td className={td}>
            {s.rules.detected} of {of}
          </td>
          <td className={td}>{formatSeconds(s.rules.medianSeconds)}</td>
        </tr>
      ))}
    </Table>
  )
}

function AgentTable({ runs }: { runs: AgentRun[] }) {
  return (
    <Table
      caption="The agent's root-cause diagnosis, one row per graded run"
      head={['Graded run', 'Correct', 'Right service', 'Diagnosed / escalated', 'Median to conclusion', 'Model calls · tokens', 'Cited evidence found']}
    >
      {runs.map((r) => (
        <tr key={r.run.url}>
          <td className={td}>
            <RunLink run={r.run} />
          </td>
          <td className={td}>
            <span className="font-medium text-white">
              {r.correct} of {r.graded}
            </span>{' '}
            <span className={meetsTarget(r.correct, r.target) ? 'text-emerald-300' : 'text-rose-300'}>({targetVerdict(r.correct, r.target)})</span>
          </td>
          <td className={td}>{r.rightService}</td>
          <td className={td}>
            {r.diagnosed} / {r.escalated}
            {r.escalatedGuessRight > 0 && <span className="text-slate-400"> (best guess right in {r.escalatedGuessRight})</span>}
          </td>
          <td className={td}>{formatSeconds(r.medianSecondsToConclusion)}</td>
          <td className={td}>
            {r.modelCalls} · {r.tokens.toLocaleString('en-GB')}
          </td>
          <td className={td}>
            {r.citationsFound} of {r.citations}
          </td>
        </tr>
      ))}
    </Table>
  )
}

// Under the outcome word: what the agent said when it was not simply right. An escalation that still carried a best
// guess shows it (the guess can be right: C05 and C06 in run 2), so "escalated" never hides a good answer.
function AgentAnswer({ cell }: { cell: AgentCell }) {
  const style = OUTCOME_STYLE[cell.outcome] ?? 'text-slate-300'
  const said = answerText(cell)
  const detail =
    cell.outcome === 'correct' || cell.outcome === 'no alert' || cell.outcome === 'not run'
      ? null
      : cell.service === null
        ? 'named no root cause'
        : cell.outcome === 'escalated'
          ? `best guess: ${said}`
          : said
  return (
    <>
      <span className={`font-medium ${style}`}>{cell.outcome}</span>
      {detail !== null && <span className="block text-xs text-slate-400">{detail}</span>}
    </>
  )
}

// Every agent run, but only the newest detector sample: with all of them the table is too wide to read. The older samples'
// rows are one click away, in the results each run links to. The newest agent run comes first: on a narrow screen the older
// ones are the part to scroll to.
function ScenarioTable({ report }: { report: EvalsReport }) {
  const newest = report.detector.length - 1
  return (
    <Table
      caption="Every chaos scenario: what really broke, whether the detector alarmed in its newest graded run, and how the agent's answer was graded in each run"
      head={['Scenario', 'What really broke', ...report.detector.slice(newest).map((s) => `Detector ${s.run.label.toLowerCase()}`), ...report.agent.map((r) => `Agent ${r.run.label.toLowerCase()}`).reverse()]}
    >
      {report.scenarios.map((row) => {
        const truth = `${row.truthService} / ${row.truthCategory}`
        return (
          <tr key={row.id}>
            <td className={td}>
              <span className="font-medium text-white">{row.id}</span> {row.name}
            </td>
            <td className={td}>{truth}</td>
            {row.detector.slice(newest).map((cell, i) => (
              <td key={`detector-${String(i)}`} className={td}>
                {cell.detected ? (
                  <span className="text-emerald-300">detected, {formatSeconds(cell.seconds)}</span>
                ) : (
                  <span className="text-rose-300">missed</span>
                )}
              </td>
            ))}
            {[...row.agent].reverse().map((cell, i) => (
              <td key={`agent-${String(i)}`} className={td}>
                <AgentAnswer cell={cell} />
              </td>
            ))}
          </tr>
        )
      })}
    </Table>
  )
}

export function Evals({ source }: { source: Source<EvalsReport> }) {
  const state = useSource(source)

  return (
    <div>
      <h1 className="text-2xl font-semibold text-white">Evals</h1>
      <p className="mt-2 max-w-2xl text-slate-400">
        The benchmark so far: the 12 chaos scenarios, each injected once per graded CI run. Two things are graded, the anomaly detector
        (does it alarm, and how fast) and the agent (does it name the real root cause).
      </p>
      <div className="mt-6 space-y-8">
        {state.status === 'loading' && <p className="text-slate-400">Loading…</p>}
        {state.status === 'error' && (
          <p role="alert" className="rounded-lg border border-rose-400/30 bg-rose-400/10 px-4 py-3 text-rose-200" title={state.message}>
            The results could not be loaded.
          </p>
        )}
        {state.status === 'ready' && <EvalsView report={state.data} />}
      </div>
    </div>
  )
}

// The report as the page shows it (exported so a test can render it without a network)
export function EvalsView({ report }: { report: EvalsReport }) {
  const detector = report.detector.at(-1)
  const agent = report.agent.at(-1)
  const { of } = report.targets
  if (!detector || !agent) return <p className="text-slate-400">No graded runs are recorded yet.</p>
  return (
    <>
      <Provenance provenance={report.provenance} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Card title={`Anomaly detector detects (newest: ${detector.run.label}, ${detector.run.date})`}>
          <Verdict value={detector.model.detected} target={report.targets.detected} of={of} />
          <p className="mt-2 text-sm text-slate-400">
            Median {formatSeconds(detector.model.medianSeconds)} to the first alarm; the SLO alert rules detected {detector.rules.detected} of {of}.
          </p>
        </Card>
        <Card title={`Agent names the real root cause (newest: ${agent.run.label}, ${agent.run.date})`}>
          <Verdict value={agent.correct} target={report.targets.correct} of={agent.graded} />
          <p className="mt-2 text-sm text-slate-400">
            {agent.graded < of && `${String(of - agent.graded)} of the ${String(of)} scenarios never ran; the target counts all ${String(of)}. `}
            Correct means the real service and category, with every cited evidence id present. It named the right service in {agent.rightService} of{' '}
            {agent.graded}.
          </p>
        </Card>
      </div>

      <section>
        <h2 className="mb-2 text-lg font-medium text-white">Anomaly detector, {report.detector.length} graded runs</h2>
        <DetectorTable samples={report.detector} of={of} />
        <p className="mt-2 text-xs text-slate-400">
          Each run is a fresh set of CI clusters. The detector raised an alarm in the minutes before a fault in some runs: those are counted, not
          hidden. Follow a run link for the full table and what it does not say.
        </p>
      </section>

      <section>
        <h2 className="mb-2 text-lg font-medium text-white">Agent, {report.agent.length} graded runs</h2>
        <AgentTable runs={report.agent} />
        <p className="mt-2 text-xs text-slate-400">
          Every run after the first came after fixes designed from earlier answers, so it is weaker proof than run 1. All of them missed the target
          and are shown as graded. With so few scenarios, one more right answer can be chance.
        </p>
      </section>

      <section>
        <h2 className="mb-2 text-lg font-medium text-white">Every scenario</h2>
        <ScenarioTable report={report} />
      </section>

      <section className="max-w-3xl rounded-lg border border-dashed border-slate-700 p-4 text-sm text-slate-400">
        <h2 className="font-medium text-slate-300">Not on this page yet</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li>A benchmark that repeats every scenario on one version of the code. So far only trial runs and one cut short by the free quota exist: evals/RESULTS.md.</li>
          <li>Recovery after an approved plan: 2 of 3 test faults (target 3 of 3), and 0 of 2 fix pull requests. See agent/results.</li>
          <li>
            The detector's false alarms on a normal day no model had seen: 1.57 % for model-v2 (target under 5 %: met), 7.23 % for model-v1 on the same day. See ADR 0021.
          </li>
        </ul>
      </section>
    </>
  )
}
