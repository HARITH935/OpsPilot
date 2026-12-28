import type { CancelReason, Order, OrderProgress } from '../shared/types'

// Where an order is, as a list of steps. The demo knows each step and its time. The backend tells only "pending",
// "confirmed" or "cancelled, because…": the live shop shows what follows from that and never guesses the rest.
export interface Step {
  label: string
  // stopped: the order ended here. skipped: it never got this far. unknown: nobody can tell
  state: 'done' | 'working' | 'waiting' | 'stopped' | 'skipped' | 'unknown'
  at?: string
  wide?: boolean // two steps in one row
}

const LABELS: Record<OrderProgress, string> = { 1: 'Order received', 2: 'Items reserved', 3: 'Payment taken', 4: 'Order confirmed' }
const ALL: OrderProgress[] = [1, 2, 3, 4]

export function stepsOf({ status, progress, stepTimes, cancelReason, createdAt }: Order): Step[] {
  if (progress !== undefined) {
    return ALL.map((step) => {
      const at = stepTimes?.[step]
      if (step <= progress) return { label: LABELS[step], state: 'done', ...(at === undefined ? {} : { at }) }
      const isNext = step === progress + 1
      if (status === 'CANCELLED') return { label: LABELS[step], state: isNext ? 'stopped' : 'skipped' }
      return { label: LABELS[step], state: isNext ? 'working' : 'waiting' }
    })
  }
  const received: Step = { label: LABELS[1], state: 'done', at: createdAt }
  if (status === 'PENDING') {
    return [received, { label: 'Checking stock and taking payment…', state: 'working', wide: true }, { label: LABELS[4], state: 'waiting' }]
  }
  const states = status === 'CONFIRMED' ? (['done', 'done', 'done'] as const) : ENDED[cancelReason ?? 'TIMEOUT']
  return [received, ...states.map((state, index) => ({ label: LABELS[ALL[index + 1] ?? 4], state }))]
}

// Items, payment, confirmed: what each reason proves about them
const ENDED: Record<CancelReason, readonly [Step['state'], Step['state'], Step['state']]> = {
  OUT_OF_STOCK: ['stopped', 'skipped', 'skipped'],
  UNKNOWN_PRODUCT: ['stopped', 'skipped', 'skipped'],
  PAYMENT_FAILED: ['done', 'stopped', 'skipped'],
  TIMEOUT: ['unknown', 'unknown', 'skipped'],
}

// The step that says how it ended: the last one, or where it stopped
export const whereItEnded = (steps: Step[]): number => {
  const stopped = steps.findIndex(({ state }) => state === 'stopped')
  return stopped === -1 ? steps.length - 1 : stopped
}

export const isUnclear = (steps: Step[]): boolean => steps.some(({ state }) => state === 'unknown')

// For the bar that goes along with the visitor through the shop
export function inShort({ status, progress }: Order): string {
  if (status !== 'PENDING') return status === 'CONFIRMED' ? 'Confirmed' : 'Cancelled'
  return progress === undefined ? 'Working on it…' : `${LABELS[progress]}…`
}
