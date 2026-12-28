import { useSyncExternalStore } from 'react'

// What the shop remembers lies in this browser's localStorage, under names that start with "dbk.". It survives a reload,
// and all tabs of this site share it. Pages never touch it: they use the modules next to this one.
const PREFIX = 'dbk.'
const VERSION = 1 // of the shape of what is stored: with another number, everything old is thrown away
const NEWS_TRAVELS = 50 // ms

const listeners = new Set<() => void>()
const known = new Map<string, { text: string | null; value: unknown }>()
let blocked = false

const tell = (): void => {
  for (const listener of listeners) listener()
}

// `shape` makes a value out of whatever lies there: an older version, another program or a curious visitor may have been
// at it. The same text gives the same object again, which is how React sees that nothing changed.
export function read<T>(name: string, shape: (stored: unknown) => T): T {
  const text = textOf(name)
  const before = known.get(name)
  if (before?.text === text) return before.value as T
  const value = shape(parsed(text))
  known.set(name, { text, value })
  return value
}

export function write(name: string, value: unknown): void {
  try {
    localStorage.setItem(PREFIX + name, JSON.stringify(value))
  } catch {
    blocked = true // switched off by the visitor, or full
  }
  tell() // this tab; the browser tells the others
}

export function forget(name?: string): void {
  if (blocked) return
  for (const key of Object.keys(localStorage)) {
    if (name === undefined ? key.startsWith(PREFIX) : key === PREFIX + name) localStorage.removeItem(key)
  }
  tell()
}

// For "read, change, write": one tab at a time, or two of them that do it at once lose one of the changes. The browser's
// lock alone is not enough. It lets the next tab in before that tab has heard what was written: in a test with four busy
// tabs, 2 of 100 changes were lost, and none when the lock was kept for another 10 ms.
export async function alone<T>(work: () => T): Promise<T> {
  const locks = (navigator as { locks?: LockManager }).locks // only on https and on localhost
  if (locks === undefined) return work()
  return locks.request('dbk', async () => {
    const result = work()
    await new Promise((resolve) => setTimeout(resolve, NEWS_TRAVELS))
    return result
  })
}

// Forgets everything, as if nobody had been here before
export function startFresh(): void {
  forget()
  write('version', VERSION)
}

// Called once, before the first page
export function openStorage(): void {
  const isNumber = (stored: unknown): number | null => (typeof stored === 'number' ? stored : null)
  if (read('version', isNumber) !== VERSION) startFresh()
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  window.addEventListener('storage', listener) // another tab wrote something
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', listener)
  }
}

export const useStored = <T>(name: string, shape: (stored: unknown) => T): T => useSyncExternalStore(subscribe, () => read(name, shape))
export const useStorageBlocked = (): boolean => useSyncExternalStore(subscribe, () => blocked)

function textOf(name: string): string | null {
  try {
    return localStorage.getItem(PREFIX + name)
  } catch {
    blocked = true
    return null
  }
}

function parsed(text: string | null): unknown {
  if (text === null) return undefined
  try {
    return JSON.parse(text)
  } catch {
    return undefined
  }
}
