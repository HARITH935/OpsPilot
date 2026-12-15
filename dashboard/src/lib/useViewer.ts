import { useCallback, useEffect, useState } from 'react'
import { REPLAY_MODE } from '../config'
import type { Viewer } from '../types/auth'
import { fetchMe, logout } from './auth'

// Who is looking: asks the gateway once on load. The Pages build has no gateway, so there everyone is anonymous.
export function useViewer(): { viewer: Viewer; logOut: () => Promise<void> } {
  const [viewer, setViewer] = useState<Viewer>(REPLAY_MODE ? { status: 'anonymous' } : { status: 'loading' })

  useEffect(() => {
    if (REPLAY_MODE) return
    let cancelled = false // StrictMode runs effects twice in dev; ignore the first answer
    fetchMe()
      .then((me) => {
        if (!cancelled) setViewer(me ? { status: 'user', me } : { status: 'anonymous' })
      })
      .catch((error: unknown) => {
        if (!cancelled) setViewer({ status: 'error', message: error instanceof Error ? error.message : String(error) })
      })
    return () => {
      cancelled = true
    }
  }, [])

  const logOut = useCallback(async () => {
    try {
      await logout(document.cookie)
      setViewer({ status: 'anonymous' })
    } catch (error: unknown) {
      setViewer({ status: 'error', message: error instanceof Error ? error.message : String(error) })
    }
  }, [])

  return { viewer, logOut }
}
