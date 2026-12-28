import type { ReactNode } from 'react'
import { Messages } from '../components/Messages'
import { ModeLine } from '../components/ModeLine'
import { TourCard } from '../components/TourCard'
import { useMotion } from '../lib/gsap'
import type { Route } from '../lib/router'
import { BottomBar } from './BottomBar'
import { CartBar } from './CartBar'
import { Header } from './Header'
import { OrderBar } from './OrderBar'
import { RecruiterBand } from './RecruiterBand'
import { ShopFoot } from './ShopFoot'
import { TroubleBanner } from './TroubleBanner'

// What every page of the shop has around it. `hero`: a band across the whole width, above the rest of the page
export function Frame({ route, hero, children }: { route: Route; hero?: ReactNode; children: ReactNode }) {
  const main = useMotion<HTMLElement>((element, gsap) => {
    gsap.from(element, { opacity: 0, duration: 0.2, ease: 'power1.out', clearProps: 'opacity' })
  }, route.page)

  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#content"
        className="sr-only z-40 rounded-control bg-white px-4 py-2 font-bold text-deep-teal focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
        onClick={(event) => {
          event.preventDefault() // the part after # is the shop's page: following this link would leave it
          main.current?.focus()
        }}
      >
        Skip to content
      </a>
      <Header route={route} />
      <RecruiterBand />
      <TroubleBanner />
      <main ref={main} id="content" tabIndex={-1} className="flex-1">
        {hero}
        <div className="mx-auto w-full max-w-[1168px] px-4 py-6 sm:px-6 sm:py-8">{children}</div>
      </main>
      <ShopFoot />
      <div className="sticky bottom-0 z-20">
        <TourCard at="shop" />
        {route.page !== 'checkout' && <OrderBar route={route} />}
        {route.page !== 'cart' && route.page !== 'checkout' && <CartBar />}
        <ModeLine />
        <BottomBar route={route} />
      </div>
      <Messages />
    </div>
  )
}
