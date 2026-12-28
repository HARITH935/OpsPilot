import { useSyncExternalStore } from 'react'
import { asMessage, CHANNEL, PREFIX, type BridgeMessage } from './bridge'

// What this page shares with DeskBasket, which lies at the same address: names in the browser's storage, and a channel
// that only says "look now" (lib/bridge.ts). The shop has its own code for the same thing: the two sites are built apart.
const listeners = new Set<() => void>()
const known = new Map<string, { text: string | null; value: unknown }>()
let channel: BroadcastChannel | null = null // a browser without it: the storage's own event tells the other tabs, a moment later

const lookAgain = (): void => {
  for (const listener of listeners) listener()
}

export function openShopChannel(): void {
  document.addEventListener('visibilitychange', lookAgain) // a tab that was asleep may have missed something
  if (!('BroadcastChannel' in window)) return
  channel = new BroadcastChannel(CHANNEL)
  channel.onmessage = ({ data }: MessageEvent<unknown>) => {
    const message = asMessage(data)
    if (message?.type === 'demo-reset') window.location.reload() // everything pretend is gone, the replay too
    else if (message !== null) lookAgain()
  }
}

export const say = (message: BridgeMessage): void => {
  channel?.postMessage(message)
}

function textOf(name: string): string | null {
  try {
    return localStorage.getItem(PREFIX + name)
  } catch {
    return null // the visitor's browser doesn't allow it
  }
}

// `shape` makes a value out of whatever lies there. The same text gives the same object: so React sees that nothing changed
export function read<T>(name: string, shape: (stored: unknown) => T): T {
  const text = textOf(name)
  const before = known.get(name)
  if (before?.text === text) return before.value as T
  let stored: unknown
  try {
    stored = text === null ? undefined : JSON.parse(text)
  } catch {
    stored = undefined
  }
  const value = shape(stored)
  known.set(name, { text, value })
  return value
}

// False: this browser keeps nothing. Null forgets
export function write(name: string, value: object | null): boolean {
  try {
    if (value === null) localStorage.removeItem(PREFIX + name)
    else localStorage.setItem(PREFIX + name, JSON.stringify(value))
  } catch {
    return false
  }
  lookAgain()
  return true
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  window.addEventListener('storage', listener)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', listener)
  }
}

export const useShared = <T>(name: string, shape: (stored: unknown) => T): T => useSyncExternalStore(subscribe, () => read(name, shape))
