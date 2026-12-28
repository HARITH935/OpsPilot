import { FAULT, isActive } from '../../shared/bridge'
import { isRecord } from '../../shared/guards'
import { faultNow } from '../bridge'
import { read, write } from '../storage'

// The bad release, as the pretend shop has it: while OpsPilot's replay says it is out, 3 of 10 orders fail, like in the
// recorded one. Always the same three of every ten, so that everybody sees the story: the first order after the release
// fails, and a second try gets through. The live shop has nothing like this: there the bad release is a real one.
const COUNTER = 'faultCounter'
const EVERY = 10
const FAIL = [0, 4, 7]

const asCounter = (stored: unknown): { faultId: string; calls: number } =>
  isRecord(stored) && typeof stored.faultId === 'string' && Number.isInteger(stored.calls) ? { faultId: stored.faultId, calls: Number(stored.calls) } : { faultId: '', calls: 0 }

// Counts this order. To be called with `alone`
export function badReleaseStrikes(): boolean {
  const fault = faultNow()
  if (!isActive(fault, Date.now())) return false
  const counter = read(COUNTER, asCounter)
  const before = counter.faultId === fault.faultId ? counter.calls : 0 // another fault: count from the start
  write(COUNTER, { faultId: fault.faultId, calls: before + 1 })
  return FAIL.includes(before % EVERY)
}

// For the test page: as if OpsPilot had said that the old version is back
export function clearFault(): void {
  const { startedAt } = faultNow()
  write(FAULT, { state: 'none', since: new Date().toISOString(), startedAt })
}
