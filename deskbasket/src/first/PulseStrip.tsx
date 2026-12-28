import { CountUp } from '../components/CountUp'
import { useEvents, useLastFault } from '../data/bridge'
import { countOrders, pulseOf, type Pulse } from '../data/pulse'
import { cn } from '../lib/cn'
import { useReveal } from '../lib/gsap'
import { showClock, useNow } from '../lib/time'
import { MODE } from '../mode'

const LOOK_AGAIN = 5000 // ms
const GROUND = 92 // px from the top, where the ticks stand

// The whole story in one picture: orders, the break, the fix. It is drawn from what the shop and OpsPilot wrote down in
// this browser, and goes on while the visitor is in the other two tabs
export function PulseStrip() {
  const events = useEvents()
  const pulse = pulseOf(events, useLastFault(), useNow(LOOK_AGAIN))
  const { placed, confirmed, failed, failedOfLastTen } = countOrders(events)
  const numbers = useReveal<HTMLDListElement>()
  return (
    <section aria-labelledby="pulse" className="mx-auto grid w-full max-w-[1168px] gap-8 px-4 py-8 sm:px-6 lg:grid-cols-[320px_1fr] lg:gap-16 lg:py-12">
      <div>
        <h2 id="pulse" className="text-title">
          The shop&apos;s pulse
        </h2>
        <dl ref={numbers} className="mt-6 grid grid-cols-2 gap-x-6 gap-y-4">
          {[
            ['Orders placed', placed],
            ['Confirmed', confirmed],
            ['Failed', failed],
            ['Failed in last 10', failedOfLastTen],
          ].map(([label = '', value = 0]) => (
            <div key={label} className="flex flex-col-reverse justify-end border-t-2 border-abyss pt-2">
              <dt className="text-small text-muted">{label}</dt>
              <dd className="text-title-wide leading-none font-extrabold tracking-[-0.03em]">
                <CountUp value={Number(value)} />
              </dd>
            </div>
          ))}
        </dl>
      </div>
      <div className="flex flex-col justify-end">
        <p aria-hidden="true" className="mb-6 flex flex-wrap gap-x-6 gap-y-1 text-small text-muted lg:justify-end">
          <span className="flex items-center gap-2">
            <Sign failed={false} /> Placed or confirmed
          </span>
          <span className="flex items-center gap-2">
            <Sign failed /> Failed or cancelled
          </span>
        </p>
        {pulse === null ? <Nothing /> : <Strip pulse={pulse} />}
      </div>
    </section>
  )
}

const across = (at: number): string => `${String(1 + at * 98)}%` // a little in from both ends

function Strip({ pulse: { from, to, ticks, fault } }: { pulse: Pulse }) {
  const failed = ticks.filter((tick) => tick.failed).length
  const minutes = Math.max(1, Math.round((to - from) / 60_000))
  const time = (at: number): string => showClock(new Date(from + at * (to - from)).toISOString())
  const [start, end] = MODE === 'live' ? ['OpsPilot replay: fault phase', 'OpsPilot replay: fixed'] : ['Fault started', 'Fixed']
  const words = [
    `The last ${minutes === 1 ? 'minute' : `${String(minutes)} minutes`}: ${String(ticks.length - failed)} times an order was placed or confirmed, ${String(failed)} times one failed or was cancelled.`,
    ...(fault === null ? [] : [`${start}: ${fault.started ? time(fault.from) : 'earlier'}.`, ...(fault.fixed ? [`${end}: ${time(fault.to)}.`] : [])]),
  ]
  return (
    <svg role="img" aria-label={words.join(' ')} width="100%" height="120" className="block overflow-visible">
      {fault !== null && <rect data-pulse="fault" x={across(fault.from)} y="0" width={`${String((fault.to - fault.from) * 98)}%`} height={GROUND} className="fill-mist-blue" />}
      {fault?.started === true && <End at={fault.from} label={start} row={0} />}
      {fault?.fixed === true && <End at={fault.to} label={end} row={1} />}
      <line x1="0" x2="100%" y1={GROUND} y2={GROUND} className="stroke-edge" strokeWidth="2" />
      {ticks.map(({ id, at, failed: isFailed }) => (
        <Tick key={id} at={across(at)} top={GROUND - 40} failed={isFailed} />
      ))}
      <text x="0" y={GROUND + 22} className="fill-muted text-note">
        {time(0)}
      </text>
      <text x="100%" y={GROUND + 22} textAnchor="end" className="fill-muted text-note">
        now
      </text>
    </svg>
  )
}

// Good and bad ones differ in height and shape, not only in colour
const lineOf = (failed: boolean) => ({ d: failed ? 'M0 10v28M-4.5 0l9 9M4.5 0l-9 9' : 'M0 18v20', strokeWidth: 3, strokeLinecap: 'round' as const, className: cn('fill-none', failed ? 'stroke-rust' : 'stroke-lagoon') })

// Something that happened to an order, with a white seam, so it can be seen on the fault's blue as well
function Tick({ at, top, failed }: { at: string; top: number; failed: boolean }) {
  const line = lineOf(failed)
  return (
    <svg x={at} y={top} data-pulse={failed ? 'failed' : 'ok'} className="overflow-visible">
      <path {...line} strokeWidth="7" className="fill-none stroke-white" />
      <path {...line} />
    </svg>
  )
}

const Sign = ({ failed }: { failed: boolean }) => (
  <svg viewBox={failed ? '-6 -2 12 42' : '-6 16 12 24'} className={failed ? 'h-[24px]' : 'h-[14px]'}>
    <path {...lineOf(failed)} />
  </svg>
)

// Where the fault began or ended. Near the right edge its words stand on the other side of the line
function End({ at, label, row }: { at: number; label: string; row: number }) {
  const leftOfIt = at > 0.7
  return (
    <svg x={across(at)} y="0" className="overflow-visible">
      <path d={`M0 0v${String(GROUND)}`} className="stroke-deep-teal" strokeWidth="2" />
      <text x={leftOfIt ? -8 : 8} y={14 + row * 18} textAnchor={leftOfIt ? 'end' : 'start'} className="fill-abyss text-note font-bold">
        {label}
      </text>
    </svg>
  )
}

function Nothing() {
  return (
    <div className="border-b-2 border-edge pb-4">
      <p className="max-w-[44ch] text-muted">Nothing was ordered here in the last 10 minutes. Every order you place in the shop shows up in this place, good or bad.</p>
    </div>
  )
}
