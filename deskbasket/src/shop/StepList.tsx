import { Check, LoaderCircle, Minus, X } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '../lib/cn'
import { showClock } from '../lib/time'
import type { Step } from './steps'

const LOOK: Record<Step['state'], { circle: string; Sign?: typeof Check; says: string }> = {
  done: { circle: 'bg-lagoon text-abyss', Sign: Check, says: 'Done' },
  working: { circle: 'bg-mist-tint text-deep-teal', Sign: LoaderCircle, says: 'In progress' },
  waiting: { circle: 'border-2 border-line', says: 'Waiting' },
  stopped: { circle: 'bg-rust text-white', Sign: X, says: 'Stopped here' },
  skipped: { circle: 'border-2 border-line', says: 'Not reached' },
  unknown: { circle: 'border-2 border-edge text-muted', Sign: Minus, says: 'Not known' },
}

// The way of an order: down the page on a phone, across it on a laptop. The words carry it all; circles and lines repeat it.
// `note`: something more to say under a step
export function StepList({ steps, note }: { steps: Step[]; note?: (index: number) => ReactNode }) {
  return (
    <ol aria-label="Steps of your order" className="sm:grid sm:grid-cols-4">
      {steps.map(({ label, state, at, wide }, index) => {
        const { circle, Sign, says } = LOOK[state]
        const next = steps[index + 1]?.state
        const quiet = state === 'waiting' || state === 'skipped' || state === 'unknown'
        return (
          <li key={label} className={cn('relative flex gap-4 pb-6 last:pb-0 sm:flex-col sm:gap-3 sm:pr-4 sm:pb-0', wide === true && 'sm:col-span-2')}>
            {next !== undefined && (
              <span
                aria-hidden="true"
                className={cn(
                  'absolute top-[36px] bottom-[4px] left-[15px] w-[2px] transition-colors duration-300 sm:top-[15px] sm:right-[4px] sm:bottom-auto sm:left-[36px] sm:h-[2px] sm:w-auto',
                  state === 'done' && (next === 'done' || next === 'working') ? 'bg-lagoon' : 'bg-line',
                )}
              />
            )}
            <span aria-hidden="true" className={cn('grid size-[32px] shrink-0 place-items-center rounded-full transition-colors duration-300', circle)}>
              {Sign !== undefined && <Sign className={cn('size-[18px]', state === 'working' && 'animate-spin')} strokeWidth={3} />}
            </span>
            <span className="min-w-0 pt-1 sm:pt-0">
              <span className={cn('block font-bold', quiet && 'font-medium text-muted')}>{label}</span>
              <span className={cn('block text-small text-muted tabular-nums', state === 'stopped' && 'font-bold text-rust', (state === 'waiting' || state === 'skipped') && 'sr-only')}>
                {at === undefined ? says : <><span className="sr-only">{says}, </span>{showClock(at)}</>}
              </span>
              {note?.(index)}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
