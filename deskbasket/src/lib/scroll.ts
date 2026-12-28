import { useEffect, useState } from 'react'

// True while the visitor scrolls back up, or is at the top: then the search box comes back into view
export function useScrollingUp(): boolean {
  const [up, setUp] = useState(true)
  useEffect(() => {
    let before = window.scrollY
    const onScroll = (): void => {
      const now = Math.max(0, window.scrollY) // iPhones scroll past the top and bounce back
      if (now < 48) setUp(true)
      else if (Math.abs(now - before) > 6) setUp(now < before) // a trembling finger is not a direction
      else return
      before = now
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => {
      window.removeEventListener('scroll', onScroll)
    }
  }, [])
  return up
}
