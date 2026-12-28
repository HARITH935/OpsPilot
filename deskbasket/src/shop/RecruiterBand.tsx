import { FaultChip } from '../components/FaultChip'
import { useRecruiter } from '../data/recruiter'
import { HealthDots } from './HealthDots'

export const REPLAY_LABEL = 'Replay of a recording' // beside everything that OpsPilot finds out: none of it is live

// Recruiter mode, on every page: what OpsPilot and the shop know of each other. A band of its own, so that nobody takes it
// for a part of the shop
export function RecruiterBand() {
  if (!useRecruiter()) return null
  return (
    <aside aria-label="Recruiter mode" className="on-abyss bg-deep-teal text-small text-white">
      <div className="mx-auto flex max-w-[1168px] flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2 sm:px-6">
        <p className="flex flex-wrap items-center gap-2">
          <FaultChip />
          <span className="text-mist-blue">{REPLAY_LABEL}</span>
        </p>
        <HealthDots />
        <a href="../opspilot/" target="opspilot" className="rounded-control font-bold underline underline-offset-4 sm:ml-auto">
          Open OpsPilot
        </a>
      </div>
    </aside>
  )
}
