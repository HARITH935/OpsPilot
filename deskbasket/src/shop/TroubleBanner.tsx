import { TriangleAlert } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Button } from '../components/ui/button'
import { loadProducts, useCatalogue } from '../data/catalogue'
import { useTrouble } from '../data/trouble'
import { NOT_REACHED, ORDERING_TROUBLE } from './texts'

// Calm, and with what to do about it. The place for it is always there, so that a screen reader hears when something comes.
// One at a time: a shop that doesn't answer at all has no smaller troubles
export function TroubleBanner() {
  const { away } = useCatalogue()
  const trouble = useTrouble()
  return (
    <div role="status" className="bg-rust-tint text-rust">
      {away ? (
        <Line text={NOT_REACHED.title}>
          <AskAgain />
        </Line>
      ) : (
        trouble && <Line text={ORDERING_TROUBLE} />
      )}
    </div>
  )
}

function Line({ text, children }: { text: string; children?: ReactNode }) {
  return (
    <div className="mx-auto flex max-w-[1168px] flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 text-small font-bold sm:px-6 sm:text-body">
      <p className="flex gap-3">
        <TriangleAlert aria-hidden="true" className="mt-1 size-[18px] shrink-0" />
        {text}
      </p>
      {children}
    </div>
  )
}

// The products stay on the page meanwhile, so this button is what shows that somebody is being asked
function AskAgain() {
  const [asking, setAsking] = useState(false)
  const ask = async (): Promise<void> => {
    setAsking(true)
    await loadProducts()
    setAsking(false)
  }
  return (
    <Button variant="secondary" disabled={asking} onClick={() => void ask()}>
      {asking ? 'Trying…' : 'Try again'}
    </Button>
  )
}
