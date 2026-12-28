import type { ReactNode } from 'react'
import { ModeLine } from '../components/ModeLine'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import { AskFirst } from '../components/ui/dialog'
import { useFault } from '../data/bridge'
import { forgetMyOrders, useMyOrders } from '../data/myOrders'
import { useStorageBlocked } from '../data/storage'
import { useTrouble } from '../data/trouble'
import { cn } from '../lib/cn'
import { showClock } from '../lib/time'
import { MODE, TEXT } from '../mode'
import { Trouble } from '../shop/Trouble'
import { OpsPilotScreen } from './OpsPilotScreen'
import { ShopScreen } from './ShopScreen'

const STEPS = ['Open the shop and place an order.', 'Open OpsPilot and start the replay.', 'Place another order and watch it fail, then recover.']

// The two apps side by side: the customers' half is light, the engineers' dark. Each half is a door to its app, and says
// what is going on behind it right now. It stays open while the visitor goes back and forth between the two.
export function FirstPage() {
  const orders = useMyOrders().length
  const fault = useFault()
  const trouble = useTrouble()
  return (
    <div className="flex min-h-dvh flex-col">
      <main className="flex flex-1 flex-col">
        <div className="mx-auto grid w-full max-w-[1168px] items-end gap-6 px-4 py-8 sm:px-6 lg:grid-cols-2 lg:gap-16">
          <div>
            <h1 className="max-w-[11ch] text-hero">DeskBasket + OpsPilot</h1>
            <p className="mt-4 text-heading leading-[1.4] text-balance">
              Customers order here. Something breaks. OpsPilot finds the cause. Ordering works again.
            </p>
          </div>
          <ol aria-label="How to play it" className="grid gap-3">
            {STEPS.map((step, index) => (
              <li key={step} className="flex items-center gap-4 border-t border-line pt-3">
                <span className="w-[32px] shrink-0 text-title leading-none font-extrabold text-lagoon tabular-nums">{index + 1}</span>
                <span className="font-bold">{step}</span>
              </li>
            ))}
          </ol>
          {useStorageBlocked() && <Trouble title="Storage is blocked." body="Your browser blocks storage, so the demo can't run here." className="lg:col-span-2" />}
        </div>
        <div className="grid flex-1 lg:grid-cols-2">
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
      </main>
      <div className="sticky bottom-0">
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
