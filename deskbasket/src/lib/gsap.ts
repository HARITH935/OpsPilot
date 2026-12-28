import { gsap } from 'gsap'
import { useLayoutEffect, useRef, type RefObject } from 'react'

// The one place that touches GSAP. For something that belongs to an element of a page, use useMotion; `gsap` itself is for
// what lives outside of the pages.
export { gsap }

// Plays an animation on one element, again whenever `when` changes. Never for a visitor who asked for less motion: they
// see the final state at once. When the element leaves the page, everything is undone and `gone` tells the listeners to go.
export function useMotion<T extends Element>(animate: (element: T, motion: typeof gsap, gone: AbortSignal) => void, when: string): RefObject<T | null> {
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

// Calls back once, when a good part of the element has come into view
export function whenSeen(element: Element, gone: AbortSignal, then: () => void): void {
  const watcher = new IntersectionObserver(
    (entries) => {
      if (!entries.some(({ isIntersecting }) => isIntersecting)) return
      watcher.disconnect()
      then()
    },
    { threshold: 0.3 },
  )
  watcher.observe(element)
  gone.addEventListener('abort', () => {
    watcher.disconnect()
  })
}

// The children of this element rise into their places one after the other, when the visitor gets there
export const useReveal = <T extends Element>(): RefObject<T | null> =>
  useMotion<T>((element, gsap, gone) => {
    const rise = gsap.from([...element.children], { y: 24, opacity: 0, duration: 0.5, ease: 'power2.out', stagger: 0.08, paused: true, clearProps: 'all' })
    whenSeen(element, gone, () => { rise.play() })
  }, 'reveal')
