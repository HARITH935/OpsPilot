import { X } from 'lucide-react'
import { useEvents } from '../data/bridge'
import { countSince, endTour, startTour, STEP_COUNT, useTour, type Tour } from '../data/tour'
import { cn } from '../lib/cn'
import { useMotion } from '../lib/gsap'
import { showClock } from '../lib/time'
import { MODE } from '../mode'
import { Button } from './ui/button'

const REPLAY = "OpsPilot's investigation is a replay of a recording. It is not live analysis."

interface Words {
  title: string
  hint: string
  site: 'shop' | 'opspilot' // where it happens
  live?: { title?: string; hint: string } // the live shop's bad release is a real one: only somebody at the command line can switch it
}

const STEPS: Words[] = [
  { title: 'Place an order', hint: 'Put anything in the cart and check out.', site: 'shop' },
  { title: 'Start the replay in OpsPilot', hint: 'A bad release goes out.', site: 'opspilot', live: { title: 'Start the OpsPilot replay (a recording)', hint: 'And type “make bad-release” in the project’s folder: only that breaks the real shop.' } },
  { title: 'Place another order', hint: 'The bad release is out, so this one fails.', site: 'shop', live: { title: 'Keep placing orders until one fails', hint: 'About 3 in 10 fail while the bad release is on.' } },
  { title: 'Press “Try again”', hint: 'The shop kept your cart, and the same order goes through.', site: 'shop' },
  {
    title: 'In OpsPilot, reject the first answer and approve the second',
    hint: 'The first one is wrong. The second one repairs the shop.',
    site: 'opspilot',
    live: { hint: 'The first one is wrong. The second one repairs the shop in the recording, not the real one.' },
  },
  { title: 'Place one more order', hint: 'The old version is back: ordering works again.', site: 'shop', live: { title: 'Type “make rollback”, then place one more order', hint: 'Only the command brings the old version back in the real shop. Then ordering works again.' } },
]
const DOORS = { shop: 'Open the shop', opspilot: 'Open OpsPilot' }

// The guide through the whole story, on the first page and in the shop. A step is done by itself when it has happened.
// `at`: the site this stands on, from where the other one opens in its own tab
export function TourCard({ at }: { at: 'first' | 'shop' }) {
  const tour = useTour()
  return tour && <Card key={tour.startedAt} tour={tour} at={at} />
}

function Card({ tour, at }: { tour: Tour; at: 'first' | 'shop' }) {
  const { done } = tour
  const words = STEPS[done.length]
  const text = useMotion<HTMLDivElement>((element, gsap) => {
    gsap.from(element, { opacity: 0, y: 8, duration: 0.25, ease: 'power2.out', clearProps: 'all' })
  }, String(done.length))
  const root = at === 'first' ? '' : '../'
  return (
    <aside
      aria-label="Tour"
      className="on-abyss mx-4 mb-2 rounded-card bg-abyss p-4 text-white shadow-3 lg:absolute lg:bottom-full lg:left-6 lg:mx-0 lg:mb-4 lg:w-[320px]"
    >
      <div className="flex items-center justify-between gap-4">
        <div aria-hidden="true" className="flex flex-1 gap-1">
          {STEPS.map(({ title }, step) => (
            <span key={title} className={cn('h-[4px] flex-1 rounded-full transition-colors duration-300', step < done.length ? 'bg-lagoon' : step === done.length ? 'bg-mist-blue' : 'bg-deep-teal')} />
          ))}
        </div>
        <button type="button" onClick={endTour} className="-m-2 flex min-h-[36px] cursor-pointer items-center gap-1 rounded-control p-2 text-note font-bold text-mist-blue hover:text-white">
          {words === undefined ? 'Close' : 'Skip tour'} <X aria-hidden="true" className="size-[14px]" />
        </button>
      </div>
      <div ref={text} role="status" className="mt-2">
        {words === undefined ? <TheEnd tour={tour} /> : <Step words={words} number={done.length + 1} />}
      </div>
      {words === undefined ? (
        <Button size="small" onClick={startTour} className="mt-3">
          Restart tour
        </Button>
      ) : (
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
          {words.site !== at && (
            <Button size="small" asChild>
              <a href={`${root}${words.site}/`} target={words.site === 'opspilot' ? 'opspilot' : 'deskbasket'}>
                {DOORS[words.site]}
              </a>
            </Button>
          )}
          {done.length > 0 && (
            <button type="button" onClick={startTour} className="min-h-[24px] cursor-pointer rounded-control text-note font-bold text-mist-blue underline underline-offset-4 hover:text-white">
              Restart tour
            </button>
          )}
        </div>
      )}
      {words?.site === 'opspilot' && <p className="mt-3 text-note text-mist-blue">{REPLAY}</p>}
    </aside>
  )
}

function Step({ words, number }: { words: Words; number: number }) {
  const { title, hint } = { ...words, ...(MODE === 'live' ? words.live : {}) }
  return (
    <>
      <p className="text-note text-mist-blue tabular-nums">
        Step {number} of {STEP_COUNT}
      </p>
      <p className="mt-1 leading-[1.35] font-bold">{title}</p>
      <p className="mt-1 text-small text-mist-blue">{hint}</p>
    </>
  )
}

function TheEnd({ tour: { startedAt, done } }: { tour: Tour }) {
  const { orders, failed } = countSince(startedAt, useEvents())
  return (
    <>
      <p className="text-note text-mist-blue">All {STEP_COUNT} steps done</p>
      <p className="mt-1 leading-[1.35] font-bold">That was the whole story.</p>
      <p className="mt-1 text-small text-mist-blue tabular-nums">
        {orders} {orders === 1 ? 'order' : 'orders'}, {failed} failed
        {MODE === 'demo' && `, fixed at ${showClock(done[4] ?? startedAt)}`}. {/* when somebody has repaired the real shop, no page knows */}
      </p>
    </>
  )
}
