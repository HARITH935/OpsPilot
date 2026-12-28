import { cn } from '../../lib/cn'
import { PICTURES, UNKNOWN } from './pictures'

// A product's picture, flat. The product's name always stands beside it, so a screen reader skips the picture
export function ProductPicture({ sku, className }: { sku: string; className?: string }) {
  return (
    <svg viewBox="0 0 160 160" aria-hidden="true" className={cn('block', className)}>
      {(PICTURES[sku] ?? UNKNOWN).map(({ art }, place) => (
        <g key={place}>{art}</g>
      ))}
    </svg>
  )
}
