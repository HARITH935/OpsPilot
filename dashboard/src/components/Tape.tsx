import type { ReactNode } from 'react'
import { clock, type Story } from '../lib/story'

const MINUTE = 60_000

// The recording as a tape, to scale: how long orders failed, when OpsPilot looked for the cause, how long a person needed.
// What hasn't been played yet is dark. Drawn for the eye only: the steps below it say the same in words
export function Tape({ story, recordedAt }: { story: Story; recordedAt: string | null }) {
  const { first, second } = story
  const from = Date.parse(story.releasedAt)
  const length = Date.parse(story.healthyAt) - from
  const place = (at: number): number => ((at - from) / length) * 100
  const piece = (a: string, b: string) => ({ left: `${String(place(Date.parse(a)))}%`, width: `${String(place(Date.parse(b)) - place(Date.parse(a)))}%` })
  const minutes = Array.from({ length: Math.floor(length / MINUTE) }, (_, index) => Math.ceil(from / MINUTE) * MINUTE + index * MINUTE)
  return (
    <div aria-hidden="true">
      <div className="relative h-14 overflow-hidden rounded-xl bg-slate-900">
        <div style={piece(story.releasedAt, story.backAt)} className="absolute inset-y-0 bg-rust" />
        <Words at={piece(first.decisionAt, second.alarmAt)}>Some orders fail</Words>
        <div style={piece(story.backAt, story.healthyAt)} className="absolute inset-y-0 bg-slate-700" />
        <Words at={piece(story.backAt, story.healthyAt)} className="max-sm:hidden">
          The old version is back
        </Words>
        {[first, second].map(({ incidentId, alarmAt, answerAt, decisionAt }) => (
          <div key={incidentId}>
            <div style={piece(alarmAt, answerAt)} className="absolute inset-y-0 bg-sky-500" />
            <div style={piece(answerAt, decisionAt)} className="absolute inset-y-0 bg-sky-200" />
          </div>
        ))}
        <div
          style={{ left: `${String(recordedAt === null ? 0 : place(Date.parse(recordedAt)))}%` }}
          className="absolute inset-y-0 right-0 border-l-2 border-white bg-slate-900 transition-[left] duration-1000 ease-out motion-reduce:transition-none"
        />
      </div>
      <div className="relative mt-1.5 h-4 text-xs text-slate-400 tabular-nums">
        {minutes.map((at, index) => (
          <span key={at} style={{ left: `${String(place(at))}%` }} className={`absolute -translate-x-1/2 ${index % 3 === 0 ? '' : 'max-sm:hidden'}`}>
            {clock(new Date(at).toISOString()).slice(0, 5)}
          </span>
        ))}
      </div>
      <p className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm text-slate-300">
        <Colour className="bg-sky-500">OpsPilot looks for the cause</Colour>
        <Colour className="bg-sky-200">it waits for a person</Colour>
      </p>
    </div>
  )
}

function Words({ at, className = '', children }: { at: { left: string; width: string }; className?: string; children: string }) {
  return (
    <span style={at} className={`absolute inset-y-0 flex items-center justify-center text-sm font-bold whitespace-nowrap text-white ${className}`}>
      {children}
    </span>
  )
}

const Colour = ({ className, children }: { className: string; children: ReactNode }) => (
  <span className="flex items-center gap-2">
    <span className={`size-3 rounded-[3px] ${className}`} />
    {children}
  </span>
)
