import { Slot } from '@radix-ui/react-slot'
import { cva, type VariantProps } from 'class-variance-authority'
import type { ComponentProps } from 'react'
import { cn } from '../../lib/cn'

// From shadcn/ui, in the shop's own look (styles.css)
const buttonLook = cva(
  'inline-flex shrink-0 cursor-pointer items-center justify-center gap-2 rounded-control font-bold whitespace-nowrap transition duration-150 active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:size-[20px] [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        primary: 'bg-lagoon text-abyss hover:shadow-2',
        secondary: 'border border-edge bg-white text-deep-teal hover:border-deep-teal hover:bg-mist-tint',
      },
      size: {
        regular: 'h-[44px] px-4 text-body',
        small: 'h-[36px] px-3 text-small',
      },
    },
    defaultVariants: { variant: 'primary', size: 'regular' },
  },
)

type ButtonProps = ComponentProps<'button'> & VariantProps<typeof buttonLook> & { asChild?: boolean }

// asChild: the look on another element, e.g. on a real link (<Button asChild><a href="…">)
export function Button({ className, variant, size, asChild = false, type = 'button', ...props }: ButtonProps) {
  const look = cn(buttonLook({ variant, size }), className)
  return asChild ? <Slot className={look} {...props} /> : <button type={type} className={look} {...props} />
}
