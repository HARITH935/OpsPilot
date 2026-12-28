import { X } from 'lucide-react'
import { useEvents } from '../data/bridge'
import { lastAttempts } from '../data/trouble'

const SHOWN = 10

// How the last ten attempts to order went, the newest on the right. Questions about an order don't count: only ordering
export function HealthDots() {
  const attempts = lastAttempts(useEvents(), SHOWN)
  const failed = attempts.filter(({ type }) => type === 'order-failed').length
  if (attempts.length === 0) return <p>No orders yet.</p>
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <span aria-hidden="true" className="flex h-[24px] items-center gap-1 rounded-full bg-white px-2">
        {attempts.map(({ id, type }) =>
          type === 'order-failed' ? (
            <X key={id} data-attempt="failed" className="size-[14px] text-rust" strokeWidth={4} />
          ) : (
            <span key={id} data-attempt="ok" className="mx-[1px] size-[12px] rounded-full bg-lagoon" />
          ),
        )}
      </span>
      <p>
        {attempts.length === 1 ? 'Last order' : `Last ${String(attempts.length)} orders`}: {attempts.length - failed} ok, {failed} failed
      </p>
    </div>
  )
}
