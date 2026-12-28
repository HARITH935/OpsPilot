import type { ComponentProps } from 'react'
import { cn } from '../../lib/cn'

// From shadcn/ui, in the shop's own look: a white sheet with a hairline border
export function Card({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn('flex flex-col gap-3 rounded-card border border-line bg-white p-3 shadow-1', className)} {...props} />
}
