import { gsap } from 'gsap'
import { useLayoutEffect, useRef, type RefObject } from 'react'

// The one place that touches GSAP.

export type Motion = typeof gsap

// Plays an animation on one element, again whenever `when` changes. Never for a visitor who asked for less motion: they
// see the final state at once. When the element leaves the page, everything is undone and `gone` tells the listeners to go.
export function useMotion<T extends Element>(animate: (element: T, motion: Motion, gone: AbortSignal) => void, when: string): RefObject<T | null> {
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
      const leaving = new AbortController()
      play.current(element, gsap, leaving.signal)
      return () => {
        leaving.abort()
      }
    })
    return () => {
      motion.revert()
    }
  }, [when])
  return ref
}
