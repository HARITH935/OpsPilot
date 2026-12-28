import { useState } from 'react'
import { useMotion, whenSeen } from '../lib/gsap'

// A number that counts up to its value once, when it comes into view. A screen reader gets the number itself
export function CountUp({ value }: { value: number }) {
  const [part, setPart] = useState(1) // of the way, from 0 to 1
  const ref = useMotion<HTMLSpanElement>((element, gsap, gone) => {
    const way = { part: 0 }
    setPart(0)
    const count = gsap.to(way, { part: 1, duration: 0.8, ease: 'power2.out', paused: true, onUpdate: () => { setPart(way.part) } })
    whenSeen(element, gone, () => { count.play() })
  }, 'count')
  return (
    <span ref={ref}>
      <span aria-hidden="true">{Math.round(value * part)}</span>
      <span className="sr-only">{value}</span>
    </span>
  )
}
