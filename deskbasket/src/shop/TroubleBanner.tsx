import { TriangleAlert } from 'lucide-react'
import { useTrouble } from '../data/trouble'
import { ORDERING_TROUBLE } from './texts'

// Calm, and with what to do about it. The place for it is always there, so that a screen reader hears when something comes
export function TroubleBanner() {
  const trouble = useTrouble()
  return (
    <div role="status" className="bg-rust-tint text-rust">
      {trouble && (
        <p className="mx-auto flex max-w-[1168px] gap-3 px-4 py-3 text-small font-bold sm:px-6 sm:text-body">
          <TriangleAlert aria-hidden="true" className="mt-1 size-[18px] shrink-0" />
          {ORDERING_TROUBLE}
        </p>
      )}
    </div>
  )
}
