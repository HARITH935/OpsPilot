import { useEffect, useState } from 'react'
import { useEvents, useSeen } from '../data/bridge'
import { showClock } from '../lib/time'

const PATIENCE = 2000 // ms. An open OpsPilot answers at once

// Recruiter mode, under a step of an order: has OpsPilot been told, and has it read it?
export function Delivered({ eventId }: { eventId: string }) {
  const sent = useEvents().some(({ id }) => id === eventId)
  const seenAt = useSeen()[eventId]
  const [patient, setPatient] = useState(true)
  useEffect(() => {
    const timer = setTimeout(() => { setPatient(false) }, PATIENCE)
    return () => {
      clearTimeout(timer)
    }
  }, [])
  if (!sent) return null
  return (
    <span className="mt-1 block border-l-2 border-deep-teal pl-2 text-note leading-[1.5] text-deep-teal tabular-nums">
      <span className="block">Sent to OpsPilot</span>
      <span className="block font-bold">{seenAt !== undefined ? `Seen by OpsPilot, ${showClock(seenAt)}` : patient ? 'Waiting for OpsPilot' : 'Saved until OpsPilot is open'}</span>
    </span>
  )
}
