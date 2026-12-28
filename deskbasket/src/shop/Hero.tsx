import { ChevronLeft, ChevronRight, Pause, Play } from 'lucide-react'
import { useEffect, useRef, useState, type FocusEvent, type ReactNode } from 'react'
import { Desk } from '../components/Desk'
import { useCatalogue } from '../data/catalogue'
import { OpsPilotScreen } from '../first/OpsPilotScreen'
import { ShopScreen } from '../first/ShopScreen'
import { cn } from '../lib/cn'
import { useMotion } from '../lib/gsap'
import { showPrice } from '../lib/money'
import { useLessMotion } from '../lib/motion'
import { LinkButton } from './LinkButton'
import { ProductPicture } from './pictures/ProductPicture'
import { UnitsLeft } from './UnitsLeft'

const SLIDES = 3
const TURN = 6000 // ms
const MAT = 'SKU-10'

// The band at the top of the shop: three slides that lie side by side in a row that scrolls. So a finger can swipe them,
// and whoever comes along with the Tab key sees the slide of the link they are on. They move on by themselves until the
// visitor takes over, and wait while the mouse or the focus is on them.
export function Hero() {
  const row = useRef<HTMLDivElement>(null)
  const [shown, setShown] = useState(0)
  const [running, setRunning] = useState(true)
  const [held, setHeld] = useState(false)
  const lessMotion = useLessMotion()

  const show = (slide: number): void => {
    row.current?.scrollTo({ left: slide * row.current.clientWidth })
  }
  const step = (by: number): void => {
    setRunning(false)
    show((shown + by + SLIDES) % SLIDES)
  }
  useEffect(() => {
    if (!running || held || lessMotion) return
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') show((shown + 1) % SLIDES)
    }, TURN)
    return () => {
      clearInterval(timer)
    }
  }, [running, held, lessMotion, shown])

  const press = 'grid size-[36px] cursor-pointer place-items-center rounded-full hover:bg-mist-tint'
  return (
    <section
      aria-roledescription="carousel"
      aria-label="In the shop now"
      className="relative"
      onPointerEnter={() => { setHeld(true) }}
      onPointerLeave={() => { setHeld(false) }}
      onFocus={() => { setHeld(true) }}
      onBlur={(event: FocusEvent) => { setHeld(event.currentTarget.contains(event.relatedTarget)) }}
    >
      <div className="absolute bottom-3 left-4 z-10 flex items-center rounded-full bg-white px-1 text-deep-teal shadow-1 sm:bottom-6 sm:left-[max(24px,calc(50%-560px))]">
        <button type="button" aria-label="Previous slide" className={press} onClick={() => { step(-1) }}>
          <ChevronLeft aria-hidden="true" className="size-[20px]" />
        </button>
        <span aria-hidden="true" className="flex items-center gap-1 px-1">
          {Array.from({ length: SLIDES }, (_, slide) => (
            <span key={slide} data-slide={slide === shown ? 'shown' : 'other'} className={cn('h-[8px] rounded-full transition-all duration-200', slide === shown ? 'w-[20px] bg-deep-teal' : 'w-[8px] bg-edge')} />
          ))}
        </span>
        <button type="button" aria-label="Next slide" className={press} onClick={() => { step(1) }}>
          <ChevronRight aria-hidden="true" className="size-[20px]" />
        </button>
        {!lessMotion && (
          <button type="button" aria-label={running ? 'Stop the slides' : 'Let the slides run'} className={press} onClick={() => { setRunning(!running) }}>
            {running ? <Pause aria-hidden="true" className="size-[16px]" /> : <Play aria-hidden="true" className="size-[16px]" />}
          </button>
        )}
      </div>
      <div
        ref={row}
        className="flex snap-x snap-mandatory overflow-x-auto scroll-smooth [scrollbar-width:none] motion-reduce:scroll-auto"
        onScroll={({ currentTarget: { scrollLeft, clientWidth } }) => { setShown(Math.round(scrollLeft / clientWidth)) }}
        onPointerDown={() => { setRunning(false) }}
      >
        <Slide number={1} className="bg-mist-blue" picture={<Desk className="absolute -right-[80px] -bottom-[32px] h-[200px] sm:-right-[180px] sm:-bottom-[64px] sm:h-[400px] lg:right-[calc(50%-640px)] lg:-bottom-[88px] lg:h-[480px]" />}>
          <Headline />
          <p className="mt-3 hidden max-w-[30ch] text-balance sm:block">Ten good things for the place where you work.</p>
        </Slide>
        <Slide number={2} className="bg-lagoon" picture={<ProductPicture sku={MAT} className="flat-shadow absolute -right-[150px] -bottom-[120px] h-[340px] -rotate-12 sm:-right-[60px] sm:-bottom-[150px] sm:h-[600px] lg:right-[calc(50%-600px)] lg:-bottom-[190px] lg:h-[720px]" />}>
          <LimitedDrop />
        </Slide>
        <Slide
          number={3}
          className="on-abyss bg-abyss text-white"
          picture={
            <div className="absolute top-[44%] -right-[120px] w-[260px] -rotate-6 sm:top-8 sm:-right-[40px] sm:w-[420px] lg:right-[calc(50%-440px)]">
              <ShopScreen trouble={false} />
              <div className="absolute top-[38%] left-[34%] w-full rounded-card bg-abyss">
                <OpsPilotScreen broken={false} />
              </div>
            </div>
          }
        >
          <h2 className="max-w-[10ch] text-title sm:text-title-wide">How this demo works</h2>
          <p className="mt-2 mb-3 max-w-[26ch] text-small text-mist-blue sm:mb-4 sm:text-body">DeskBasket is a pretend shop. See what it was built for.</p>
          <a href="../" className="inline-flex h-[36px] items-center rounded-control bg-white px-3 text-small font-bold text-deep-teal hover:bg-mist-tint sm:h-[44px] sm:px-4 sm:text-body">
            See how it works
          </a>
        </Slide>
      </div>
    </section>
  )
}

function Slide({ number, className, picture, children }: { number: number; className: string; picture: ReactNode; children: ReactNode }) {
  return (
    <div role="group" aria-roledescription="slide" aria-label={`${String(number)} of ${String(SLIDES)}`} className={cn('relative h-[240px] w-full shrink-0 snap-start overflow-hidden sm:h-[360px]', className)}>
      {picture}
      <div className="relative mx-auto h-full max-w-[1168px] px-4 pt-4 sm:px-6 sm:pt-12">{children}</div>
    </div>
  )
}

let read = false // the headline comes in once, not every time somebody comes back to the page

function Headline() {
  const ref = useMotion<HTMLHeadingElement>((headline, gsap) => {
    if (read) return
    gsap.from(headline.querySelectorAll('[data-line]'), {
      yPercent: 105,
      duration: 0.6,
      ease: 'power4.out',
      stagger: 0.12,
      onComplete: () => {
        read = true
      },
    })
  }, 'headline')
  return (
    <h1 ref={ref} className="text-hero">
      {['Desk gear,', 'fast'].map((line, index) => (
        <span key={line} className="-mb-[0.14em] block overflow-hidden pb-[0.14em]">
          <span data-line className="block">
            {index > 0 && ' '}
            {line}
          </span>
        </span>
      ))}
    </h1>
  )
}

function LimitedDrop() {
  const mat = useCatalogue().products.find(({ sku }) => sku === MAT)
  return (
    <>
      <h2 className="max-w-[12ch] text-title sm:text-title-wide">Limited drop: Desk Mat</h2>
      <div className="mt-2 mb-3 min-h-[28px] sm:mb-4 sm:min-h-[60px]">
        {mat !== undefined && (
          <div className="flex flex-wrap items-center gap-x-4 sm:block">
            <p className="text-price font-bold tabular-nums">{showPrice(mat.price)}</p>
            <UnitsLeft available={mat.available} />
          </div>
        )}
      </div>
      <LinkButton to={{ page: 'product', sku: MAT }} secondary>
        See the desk mat
      </LinkButton>
    </>
  )
}
