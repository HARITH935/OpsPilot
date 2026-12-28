import { cva, type VariantProps } from 'class-variance-authority'
import type { ComponentProps } from 'react'
import { cn } from '../../lib/cn'

// From shadcn/ui, in the shop's own look: a short word on a small tinted shape
const badgeLook = cva('inline-flex w-fit shrink-0 items-center gap-1 rounded-full px-2 text-note font-bold whitespace-nowrap', {
  variants: {
    variant: {
      calm: 'bg-mist-blue text-abyss',
      open: 'border border-edge bg-white text-abyss', // not decided yet
      attention: 'bg-rust text-white', // low stock, sold out, cancelled: always with its word, never colour alone
    },
  },
  defaultVariants: { variant: 'calm' },
})

export function Badge({ className, variant, ...props }: ComponentProps<'span'> & VariantProps<typeof badgeLook>) {
  return <span className={cn(badgeLook({ variant }), className)} {...props} />
}
