import type { ComponentProps } from 'react'
import { cn } from '../../lib/cn'

// From shadcn/ui, in the shop's own look: where something is about to appear, a tinted block with a light passing over it
export function Skeleton({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      aria-hidden="true"
      className={cn(
        'relative overflow-hidden rounded-control bg-mist-tint before:absolute before:inset-0 before:-translate-x-full before:animate-shimmer before:bg-linear-to-r before:from-transparent before:via-white before:to-transparent',
        className,
      )}
      {...props}
    />
  )
}
