import { useEffect } from 'react'
import { asEvents, asSeen, EVENTS, SEEN, VERSION } from './bridge'
import { read, say, useShared, write } from './shopStore'

// Writes down when each piece of the shop's news was read here, so that the shop can show that it arrived. Only for news
// that is still in the shop's list: the two lists never grow apart
export function confirmSeen(now: number): void {
  const events = read(EVENTS, asEvents)
  const seen = read(SEEN, asSeen)
  if (events.every(({ id }) => seen[id] !== undefined)) return
  write(SEEN, Object.fromEntries(events.map(({ id }) => [id, seen[id] ?? new Date(now).toISOString()])))
  say({ v: VERSION, id: `seen-${String(now)}`, type: 'events-seen', payload: {} })
}

// On every page of OpsPilot: whoever reads an incident meanwhile still has it open
export function useConfirmSeen(): void {
  const events = useShared(EVENTS, asEvents)
  useEffect(() => {
    confirmSeen(Date.now())
  }, [events])
}
