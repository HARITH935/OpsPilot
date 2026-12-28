import type { ComponentProps } from 'react'

// The shop's mark: a "D" lying on its flat side is a basket, the arc is its handle, the line between them is the desk
export function Mark(props: ComponentProps<'svg'>) {
  return (
    <svg viewBox="0 0 32 32" fill="none" aria-hidden="true" {...props}>
      <path d="M9.5 12a6.5 6.5 0 0 1 13 0" stroke="var(--color-mist-blue)" strokeWidth="3" strokeLinecap="round" />
      <path d="M3 15h26" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
      <path d="M6.5 18.6h19a9.5 9.5 0 0 1-19 0z" fill="var(--color-lagoon)" />
    </svg>
  )
}
