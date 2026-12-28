import { gsap } from '../lib/gsap'
import { wantsLessMotion } from '../lib/motion'

// A small dot goes from the pressed button to the cart in the header, and the number there jumps once: where did it go?
export function flyToCart(from: Element): void {
  const cart = document.querySelector('header [data-cart]')
  if (cart === null || wantsLessMotion()) return
  const middle = (element: Element): { x: number; y: number } => {
    const { left, top, width, height } = element.getBoundingClientRect()
    return { x: left + width / 2, y: top + height / 2 }
  }
  const start = middle(from)
  const end = middle(cart)
  const dot = document.createElement('span')
  dot.setAttribute('aria-hidden', 'true')
  dot.className = 'pointer-events-none fixed top-0 left-0 z-40 -mt-2 -ml-2 size-[16px] rounded-full bg-lagoon'
  document.body.append(dot)
  // Across at one speed and up at another: a bow, not a straight line
  gsap.fromTo(dot, { x: start.x }, { x: end.x, duration: 0.4, ease: 'power1.in' })
  gsap.fromTo(
    dot,
    { y: start.y },
    {
      y: end.y,
      duration: 0.4,
      ease: 'power2.out',
      onComplete: () => {
        dot.remove()
        const count = cart.querySelector('[data-count]')
        if (count !== null) gsap.fromTo(count, { scale: 1.45 }, { scale: 1, duration: 0.45, ease: 'bounce.out', clearProps: 'transform' })
      },
    },
  )
}
