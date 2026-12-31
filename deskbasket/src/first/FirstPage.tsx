import type { ReactNode } from 'react'
import { Desk } from '../components/Desk'
import { Headline } from '../components/Headline'
import { ModeLine } from '../components/ModeLine'
import { TourCard } from '../components/TourCard'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { AskFirst } from '../components/ui/dialog'
import { useFault } from '../data/bridge'
import { forgetMyOrders, useMyOrders } from '../data/myOrders'
import { useStorageBlocked } from '../data/storage'
import { startTour, useTour } from '../data/tour'
import { useTrouble } from '../data/trouble'
import { cn } from '../lib/cn'
import { showClock } from '../lib/time'
import { MODE, TEXT } from '../mode'
import { Trouble } from '../shop/Trouble'
import { HowItWorks } from './HowItWorks'
import { OpsPilotScreen } from './OpsPilotScreen'
import { PulseStrip } from './PulseStrip'
import { ShopScreen } from './ShopScreen'

const CODE = 'https://github.com/HARITH935/OpsPilot' // both apps, and everything behind them

// The two apps side by side: the customers' half is light, the engineers' dark. Each half is a door to its app, and says
// what is going on behind it right now. It stays open while the visitor goes back and forth between the two.
export function FirstPage() {
  const orders = useMyOrders().length
  const fault = useFault()
  const trouble = useTrouble()
  const touring = useTour() !== null
  const blocked = useStorageBlocked()
  return (
    <div className="flex min-h-dvh flex-col">
      <main className="flex flex-1 flex-col">
        <div className="relative overflow-hidden bg-mist-blue">
          {/* 941px: in a window of middle size the desk starts right of the words, never under them */}
          <Desk className="absolute -right-[112px] -bottom-[104px] h-[230px] max-[350px]:-right-[176px] sm:right-[min(-180px,calc(100%-941px))] sm:-bottom-[64px] sm:h-[400px] lg:right-[calc(50%-640px)] lg:-bottom-[88px] lg:h-[480px]" />
          <div className="relative mx-auto flex min-h-[392px] w-full max-w-[1168px] flex-col items-start px-4 py-8 sm:min-h-[360px] sm:justify-center sm:px-6 lg:min-h-[376px]">
            <Headline lines={['DeskBasket', '+ OpsPilot']} />
            <p className="mt-3 max-w-[30ch] text-heading leading-[1.4] text-balance">Customers order here. Something breaks. OpsPilot finds the cause. Ordering works again.</p>
            {blocked && <Trouble title="Storage is blocked." body="Your browser blocks storage, so the demo can't run here." className="mt-6" />}
            {/* On a phone the link goes below the button: beside it is the desk */}
            <div className="mt-6 flex flex-col items-start gap-2 sm:flex-row sm:items-center sm:gap-6">
              {!touring && !blocked && <Button onClick={startTour}>Take the tour</Button>}
              <a href={CODE} target="_blank" rel="noopener" className="rounded-control py-2 font-bold text-deep-teal underline underline-offset-4">
                See the code
              </a>
            </div>
          </div>
        </div>
        <div className="grid lg:grid-cols-2">
          <Side
            name="DeskBasket"
            purpose="Customers browse, order and track."
            chip={orders === 0 ? <Badge variant="open">No orders yet</Badge> : <Badge>{`Orders: ${String(orders)} placed on this device`}</Badge>}
            door={{ to: 'shop/', text: 'Open the shop' }}
            screen={<ShopScreen trouble={trouble} />}
            className="bg-mist-tint lg:pr-8 lg:[&>div]:ml-auto"
          >
            {MODE === 'live' && (
              <p className="max-w-[60ch] text-muted">Live mode: this shop talks to a real test backend. The bad release is switched on and off outside this page.</p>
            )}
            <AskFirst button={TEXT.forget} question={TEXT.forgetAsk} yes={TEXT.forget} onYes={forgetMyOrders} />
          </Side>
          <Side
            name="OpsPilot"
            purpose="Engineers read the evidence and approve the fix."
            chip={fault === null ? <Badge variant="open">Fault: none</Badge> : <Badge variant="attention">{`Fault: active since ${showClock(fault.startedAt)}`}</Badge>}
            door={{ to: 'opspilot/', text: 'Open OpsPilot' }}
            screen={<OpsPilotScreen broken={fault !== null} />}
            className="on-abyss bg-abyss text-white lg:pl-8"
          >
            <p className="max-w-[60ch] text-mist-blue">
              OpsPilot's investigation is a replay of a recording from a real test run, shown faster than it happened. It is not live analysis.
            </p>
            <p className="max-w-[60ch] text-mist-blue">
              This is a fault it solved on its second try. In its last test it found the right cause in {OPSPILOT_LAST_TEST.right} of {OPSPILOT_LAST_TEST.of} faults.{' '}
              <a href="opspilot/#/evals" target="_blank" rel="noopener" className="rounded-control font-bold text-white underline underline-offset-4">
                See all results
              </a>
            </p>
          </Side>
        </div>
        <PulseStrip />
        <HowItWorks />
      </main>
      <div className="sticky bottom-0 z-20">
        <TourCard at="first" />
        <ModeLine />
      </div>
    </div>
  )
}

interface SideProps {
  name: string
  purpose: string
  chip: ReactNode
  door: { to: string; text: string }
  screen: ReactNode
  className: string
  children: ReactNode
}

function Side({ name, purpose, chip, door, screen, className, children }: SideProps) {
  return (
    <section aria-label={name} className={cn('px-4 py-6 sm:px-6 lg:py-8', className)}>
      <div className="mx-auto flex h-full max-w-[528px] flex-col gap-6 lg:mx-0">
        <div className="flex flex-wrap items-end justify-between gap-4 lg:flex-nowrap">
          <div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <h2 className="text-title">{name}</h2>
              {chip}
            </div>
            <p className="mt-1">{purpose}</p>
          </div>
          <Button asChild>
            <a href={door.to} target="_blank" rel="noopener">
              {door.text}
            </a>
          </Button>
        </div>
        {screen}
        <div className="mt-auto grid justify-items-start gap-2 text-small">{children}</div>
      </div>
    </section>
  )
}
