import { cn } from '../../lib/cn'
import { PICTURES, UNKNOWN } from './pictures'

// A product, flat, for a place inside another drawing: 160 by 160
export const ProductArt = ({ sku }: { sku: string }) => (PICTURES[sku] ?? UNKNOWN).map(({ art }, layer) => <g key={layer}>{art}</g>)

// A product's picture. The product's name always stands beside it, so a screen reader skips the picture
export function ProductPicture({ sku, className }: { sku: string; className?: string }) {
  return (
    <svg viewBox="0 0 160 160" aria-hidden="true" className={cn('block', className)}>
      <ProductArt sku={sku} />
    </svg>
  )
}
