import { TriangleAlert } from 'lucide-react'
import type { ReactNode } from 'react'
import { Button } from '../components/ui/button'
import { cn } from '../lib/cn'

// Something didn't work: what, and what to do about it
export function Trouble({ title, body, children, className }: { title: string; body?: string; children?: ReactNode; className?: string }) {
  return (
    <div role="alert" className={cn('flex max-w-[640px] gap-3 rounded-card bg-rust-tint p-4 sm:p-6', className)}>
      <TriangleAlert aria-hidden="true" className="mt-1 size-[20px] shrink-0 text-rust" />
      <div>
        <p className="text-heading leading-[1.3] font-bold text-rust">{title}</p>
        {body !== undefined && <p className="mt-1">{body}</p>}
        <div className="mt-4 flex flex-wrap gap-3">{children}</div>
      </div>
    </div>
  )
}

export function TryAgain({ onClick, disabled = false }: { onClick: () => void; disabled?: boolean }) {
  return (
    <Button onClick={onClick} disabled={disabled}>
      Try again
    </Button>
  )
}
