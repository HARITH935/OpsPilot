import { useEffect, useState } from 'react'
import type { HealthSnapshot } from '../types/health'
import type { HealthSource } from './healthSource'
import { watchSource, type Timers } from './useSource'

export type Health =
  | { status: 'loading' }
  | { status: 'ready'; snapshot: HealthSnapshot }
  | { status: 'error'; message: string }

export type { Timers } from './useSource'

// The Overview's name for watchSource: same loop, the loaded value is called `snapshot`
export function watchHealth(source: HealthSource, onChange: (health: Health) => void, timers?: Timers): () => void {
  return watchSource(
    source,
    (state) => {
      onChange(state.status === 'ready' ? { status: 'ready', snapshot: state.data } : state)
    },
    timers,
  )
}

export function useHealth(source: HealthSource): Health {
  const [health, setHealth] = useState<Health>({ status: 'loading' })
  useEffect(() => watchHealth(source, setHealth), [source])
  return health
}
