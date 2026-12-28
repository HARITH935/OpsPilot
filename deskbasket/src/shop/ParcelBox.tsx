import { CircleQuestionMark, CircleSlash, Clock, CreditCard, type LucideIcon } from 'lucide-react'
import { useRef } from 'react'
import { Mark } from '../components/Mark'
import { cn } from '../lib/cn'
import { useMotion } from '../lib/gsap'
import type { CancelReason, OrderItem } from '../shared/types'
import { ProductArt } from './pictures/ProductPicture'

// The lid's two halves, in the three places they have on their way: folded out, upright, and shut
const LEFT = { open: '60,92 74,74 42,60 26,80', up: '60,92 74,74 74,36 60,50', shut: '60,92 74,74 120.5,74 120.5,92' }
const RIGHT = { open: '180,92 166,74 198,60 214,80', up: '180,92 166,74 166,36 180,50', shut: '180,92 166,74 119.5,74 119.5,92' }
const PLACES = [[120], [98, 142], [93, 120, 148]] // where one, two or three things stand in the box: none looks out at the side
const LEANING = [-9, 7, -5] // degrees
const PEEPING = -46 // from the bottom of the box to where a thing looks out of it

const REASONS: Record<CancelReason, LucideIcon> = { OUT_OF_STOCK: CircleSlash, UNKNOWN_PRODUCT: CircleQuestionMark, PAYMENT_FAILED: CreditCard, TIMEOUT: Clock }

interface Parcel {
  step: 0 | 1 | 2 | 3 | 4 // nothing known, box open, things in it, shut and sealed, on its way
  working?: boolean // the live shop doesn't say how far it is: the box is open, and something goes on
  cancelled?: CancelReason | null
  items: OrderItem[]
  className?: string
}

// The order as a parcel. Only a picture: the list of steps below says the same in words. What it shows is always drawn as
// it is now; the animations only lead there from what it was before. So a reload can't show it half packed.
export function ParcelBox({ step, working = false, cancelled = null, items, className }: Parcel) {
  const look = cancelled !== null ? 'cancelled' : working ? 'working' : `step-${String(step)}`
  const packed = step >= 2 && cancelled === null
  const shut = step >= 3 && cancelled === null
  const Reason = cancelled === null ? null : REASONS[cancelled]
  const kinds = items.slice(0, 3)

  const before = useRef<number | null>(null) // the step it showed last
  const ref = useMotion<SVGSVGElement>((picture, gsap) => {
    const was = before.current
    before.current = step
    const part = (name: string): Element[] => [...picture.querySelectorAll(`[data-part="${name}"]`)]
    if (was === null) {
      if (step > 0) gsap.from(part('box'), { y: 14, opacity: 0, duration: 0.35, ease: 'power2.out' })
      if (!shut) gsap.from(part('left'), { attr: { points: LEFT.up }, duration: 0.45, ease: 'power2.out' })
      if (!shut) gsap.from(part('right'), { attr: { points: RIGHT.up }, duration: 0.45, ease: 'power2.out' })
    }
    if (working) {
      gsap.to(part('box'), { y: -6, duration: 1.1, ease: 'sine.inOut', yoyo: true, repeat: -1 })
      gsap.to(part('shadow'), { scaleX: 0.9, transformOrigin: '50% 50%', duration: 1.1, ease: 'sine.inOut', yoyo: true, repeat: -1 })
    }
    if (was === null || working) return
    const story = gsap.timeline()
    if (cancelled !== null) {
      story.from(part('box'), { rotation: 8, svgOrigin: '180 174', duration: 0.5, ease: 'back.out(3)' })
      story.from(part('crack'), { strokeDashoffset: 1, duration: 0.35, ease: 'power1.in' }, 0.1)
      story.from(part('reason'), { scale: 0, transformOrigin: '50% 50%', duration: 0.35, ease: 'back.out(2)' }, 0.35)
      return
    }
    if (was < 2 && packed) {
      story.from(part('thing'), { y: -90, duration: 0.5, ease: 'bounce.out', stagger: 0.12 })
      story.from(part('thing'), { opacity: 0, duration: 0.1, stagger: 0.12 }, 0)
    }
    if (was < 3 && shut) {
      if (was === 2) story.from(part('thing'), { y: PEEPING, duration: 0.2, ease: 'power2.in' })
      const shutting = story.duration()
      for (const [side, { open, up, shut: end }] of [['left', LEFT], ['right', RIGHT]] as const) {
        story.fromTo(part(side), { attr: { points: open } }, { attr: { points: up }, duration: 0.18, ease: 'power1.in' }, shutting)
        story.to(part(side), { attr: { points: end }, duration: 0.18, ease: 'power1.out' }, shutting + 0.18)
      }
      story.from(part('tape'), { scaleY: 0, transformOrigin: '50% 0%', duration: 0.25, ease: 'power2.out' })
    }
    if (was < 4 && step === 4) {
      story.from(part('box'), { y: 12, duration: 0.4, ease: 'back.out(2)' })
      story.from(part('badge'), { scale: 0, transformOrigin: '50% 50%', duration: 0.4, ease: 'back.out(2.5)' }, '<0.1')
    }
  }, look)

  return (
    <svg ref={ref} viewBox="22 38 196 150" aria-hidden="true" data-parcel={look} className={cn('overflow-visible', className)}>
      <ellipse data-part="shadow" cx="120" cy="178" rx={step === 4 ? 62 : 74} ry="7" className="fill-abyss opacity-15" />
      {(step > 0 || cancelled !== null) && (
        <g transform={cancelled !== null ? 'rotate(-8 180 174)' : step === 4 ? 'translate(0 -12)' : undefined}>
          <g data-part="box">
            <path d="M60 92 74 74h92l14 18z" className="fill-abyss" />
            {packed &&
              kinds.map(({ sku }, place) => (
                <g key={sku} data-part="thing">
                  <g transform={`translate(${String(PLACES[kinds.length - 1]?.[place] ?? 120)} ${String(shut ? 130 : 130 + PEEPING)}) rotate(${String(LEANING[place] ?? 0)}) scale(0.4) translate(-80 -80)`}>
                    <ProductArt sku={sku} />
                  </g>
                </g>
              ))}
            <polygon data-part="left" points={shut ? LEFT.shut : LEFT.open} className="fill-muted" />
            <polygon data-part="right" points={shut ? RIGHT.shut : RIGHT.open} className="fill-muted" />
            <rect x="60" y="92" width="120" height="84" rx="3" className="fill-deep-teal" />
            {shut && <path data-part="tape" d="M112 74h16v42h-16z" className="fill-lagoon" />}
            <rect x="70" y="128" width="50" height="38" rx="4" className="fill-white" />
            {Reason === null ? (
              <Mark x="74" y="131" width="20" height="20" className="text-deep-teal" />
            ) : (
              <g data-part="reason">
                <Reason x="75" y="131" width="19" height="19" className="text-rust" strokeWidth={2.5} />
              </g>
            )}
            <path d="M99 137h15M99 144h11M75 157h39" className="fill-none stroke-edge" strokeWidth="2.5" strokeLinecap="round" />
            {cancelled !== null &&
              ['stroke-rust-tint', 'stroke-rust'].map((colour, under) => (
                <path key={colour} data-part="crack" d="M158 92l-8 17 13 12-10 16 12 13-6 14" pathLength="1" strokeDasharray="1" className={cn('fill-none', colour)} strokeWidth={under === 0 ? 8 : 4} strokeLinejoin="round" strokeLinecap="round" />
              ))}
          </g>
          {step === 4 && (
            <g data-part="badge">
              <circle cx="180" cy="80" r="18" className="fill-lagoon stroke-white" strokeWidth="4" />
              <path d="M172 80.5l5.5 5.5 11-11.5" className="fill-none stroke-abyss" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" />
            </g>
          )}
        </g>
      )}
    </svg>
  )
}
