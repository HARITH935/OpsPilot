import { gsap } from 'gsap'
import { useLayoutEffect, useRef, type RefObject } from 'react'

// The one place that touches GSAP (its plugins get registered here too, when the first page needs one).

// Plays an animation on one element, again whenever `when` changes. Never for a visitor who asked for less motion: they
// see the final state at once. Everything is undone when the element leaves the page.
export function useMotion<T extends HTMLElement>(animate: (element: T, motion: typeof gsap) => void, when: string): RefObject<T | null> {
  const ref = useRef<T>(null)
  const play = useRef(animate)
  useLayoutEffect(() => {
    play.current = animate
  })
  useLayoutEffect(() => {
    const element = ref.current
    if (element === null) return
    const motion = gsap.matchMedia(element)
    motion.add('(prefers-reduced-motion: no-preference)', () => {
      play.current(element, gsap)
    })
    return () => {
      motion.revert()
    }
  }, [when])
  return ref
}
