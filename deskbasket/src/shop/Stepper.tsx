import { Minus, Plus } from 'lucide-react'
import { cn } from '../lib/cn'

const press = 'grid h-full w-[40px] shrink-0 cursor-pointer place-items-center rounded-control transition duration-150 active:scale-[0.9] disabled:pointer-events-none disabled:opacity-40'

// − 2 +
export function Stepper({ name, qty, onLess, onMore, leastIsOne = false, className }: {
  name: string
  qty: number
  onLess: () => void
  onMore: () => void
  leastIsOne?: boolean // choosing how many to add. In the cart, one less than 1 takes the line away
  className?: string
}) {
  return (
    <div role="group" aria-label={`How many ${name}`} className={cn('flex h-[44px] w-[136px] items-center justify-between rounded-control border border-edge bg-white', className)}>
      <button type="button" aria-label={`One less: ${name}`} disabled={leastIsOne && qty === 1} onClick={onLess} className={press}>
        <Minus aria-hidden="true" className="size-[18px]" />
      </button>
      <span aria-live="polite" className="font-bold tabular-nums">{qty}</span>
      <button type="button" aria-label={`One more: ${name}`} onClick={onMore} className={press}>
        <Plus aria-hidden="true" className="size-[18px]" />
      </button>
    </div>
  )
}
