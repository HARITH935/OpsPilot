import { cn } from '../lib/cn'
import { useMotion } from '../lib/gsap'

let read = false // it comes in once, not every time somebody comes back to the page

// The title of a front page. Its lines rise into place one after the other
export function Headline({ lines, className }: { lines: string[]; className?: string }) {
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
    <h1 ref={ref} className={cn('text-hero', className)}>
      {lines.map((line, index) => (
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
