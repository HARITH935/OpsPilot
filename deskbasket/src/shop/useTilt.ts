import type { RefObject } from 'react'
import { useMotion } from '../lib/gsap'
import { hasMouse } from '../lib/motion'

const FURTHEST = 8 // degrees

// Lets a card lean toward the mouse, with a soft light where the mouse is ([data-glare]). Not for fingers: they have
// nothing to hover with
export function useTilt(): RefObject<HTMLDivElement | null> {
  return useMotion<HTMLDivElement>((card, gsap, gone) => {
    const glare = card.querySelector('[data-glare]')
    if (glare === null || !hasMouse()) return
    gsap.set(card, { transformPerspective: 900 })
    const how = { duration: 0.35, ease: 'power2.out' }
    const [turnX, turnY, glareX, glareY, light] = [
      gsap.quickTo(card, 'rotationX', how),
      gsap.quickTo(card, 'rotationY', how),
      gsap.quickTo(glare, 'xPercent', how),
      gsap.quickTo(glare, 'yPercent', how),
      gsap.quickTo(glare, 'opacity', how),
    ]
    card.addEventListener(
      'pointermove',
      ({ clientX, clientY }) => {
        const { left, top, width, height } = card.getBoundingClientRect()
        const across = Math.min(Math.max((clientX - left) / width, 0), 1) - 0.5
        const down = Math.min(Math.max((clientY - top) / height, 0), 1) - 0.5
        turnY(across * 2 * FURTHEST)
        turnX(-down * 2 * FURTHEST)
        glareX(across * 100)
        glareY(down * 100)
        light(1)
      },
      { signal: gone },
    )
    card.addEventListener(
      'pointerleave',
      () => {
        turnX(0)
        turnY(0)
        light(0)
      },
      { signal: gone },
    )
  }, 'tilt')
}
