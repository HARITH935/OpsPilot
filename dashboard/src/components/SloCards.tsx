import { sloCards } from '../lib/health'
import type { HealthSnapshot } from '../types/health'
import { STATUS_COLOURS, STATUS_WORDS } from './status'

export function SloCards({ snapshot }: { snapshot: HealthSnapshot }) {
  return (
    <section aria-label="Service level objectives" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {sloCards(snapshot).map((card) => {
        const colour = STATUS_COLOURS[card.status]
        return (
          <div key={card.id} className="rounded-lg border bg-slate-900 p-4" style={{ borderColor: colour.border }}>
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">{card.label}</p>
            <p className="mt-2 text-2xl font-semibold text-white">{card.value}</p>
            <p className="mt-1 text-xs text-slate-400">{card.target}</p>
            <p className="mt-2 text-xs" style={{ color: colour.text }}>
              {card.id !== 'traffic' && `${STATUS_WORDS[card.status]}${card.detail ? ' · ' : ''}`}
              {card.detail}
            </p>
          </div>
        )
      })}
    </section>
  )
}
