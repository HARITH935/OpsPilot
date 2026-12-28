import { useSyncExternalStore } from 'react'

// Has the visitor asked their computer for less motion? Then everything here changes at once, without a movement
const question = (): MediaQueryList => window.matchMedia('(prefers-reduced-motion: reduce)')
export const wantsLessMotion = (): boolean => question().matches

function subscribe(listener: () => void): () => void {
  const asked = question()
  asked.addEventListener('change', listener)
  return () => {
    asked.removeEventListener('change', listener)
  }
}

export const useLessMotion = (): boolean => useSyncExternalStore(subscribe, wantsLessMotion)

// A mouse that can hover over things, and not a finger
export const hasMouse = (): boolean => window.matchMedia('(hover: hover) and (pointer: fine)').matches
