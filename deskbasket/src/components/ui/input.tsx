import type { ComponentProps } from 'react'
import { cn } from '../../lib/cn'

// From shadcn/ui, in the shop's own look. 16 px text: phones zoom into a field with anything smaller
export function Input({ className, ...props }: ComponentProps<'input'>) {
  return (
    <input
      className={cn('h-[44px] w-full min-w-0 rounded-control border border-edge bg-white px-3 text-body text-abyss placeholder:text-muted', className)}
      {...props}
    />
  )
}
