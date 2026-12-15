import { useEffect, useState } from 'react'
import type { HealthSnapshot } from '../types/health'
import type { HealthSource } from './healthSource'

export type Health =
  | { status: 'loading' }
  | { status: 'ready'; snapshot: HealthSnapshot }
  | { status: 'error'; message: string }

// Loads a snapshot once when the page opens (a live source will poll; the recorded one never changes)
export function useHealth(source: HealthSource): Health {
  const [health, setHealth] = useState<Health>({ status: 'loading' })

  useEffect(() => {
    let cancelled = false // StrictMode runs effects twice in dev; ignore the first answer
    source
      .load()
      .then((snapshot) => {
        if (!cancelled) setHealth({ status: 'ready', snapshot })
      })
      .catch((error: unknown) => {
        if (!cancelled) setHealth({ status: 'error', message: error instanceof Error ? error.message : String(error) })
      })
    return () => {
      cancelled = true
    }
  }, [source])

  return health
}
