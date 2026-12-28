import { Check, CircleSlash, Hourglass } from 'lucide-react'

const FEW = 5

// How much there is, in words and with a sign, never by colour alone
export function StockNote({ available }: { available: number }) {
  if (available > FEW) {
    return (
      <p className="flex items-center gap-2">
        <Check aria-hidden="true" className="size-[20px] text-lagoon" /> In stock
      </p>
    )
  }
  const Sign = available === 0 ? CircleSlash : Hourglass
  return (
    <p className="flex items-center gap-2 font-bold text-rust">
      <Sign aria-hidden="true" className="size-[18px]" /> {available === 0 ? 'Sold out' : `Only ${String(available)} left`}
    </p>
  )
}

export const isScarce = (available: number): boolean => available <= FEW
