import { useState } from 'react'
import { cn } from '../lib/cn'
import { isScarce } from './StockNote'

const MOST_DOTS = 12

// The limited drop, counted: one dot for every piece that is left. When an order takes one, in this tab or in another, its
// dot goes
export function UnitsLeft({ available }: { available: number }) {
  const [most, setMost] = useState(available)
  if (available > most) setMost(available)
  return (
    <p className="flex items-center gap-2 font-bold tabular-nums">
      {available === 0 ? 'Sold out' : `${isScarce(available) ? 'Only ' : ''}${String(available)} left`}
      {most <= MOST_DOTS && (
        <span aria-hidden="true" className="flex gap-1">
          {Array.from({ length: most }, (_, unit) => (
            <span key={unit} data-unit={unit < available ? 'left' : 'gone'} className={cn('size-[14px] rounded-full bg-abyss transition-transform duration-300', unit >= available && 'scale-0')} />
          ))}
        </span>
      )}
    </p>
  )
}
