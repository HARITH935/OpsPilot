import { vi } from 'vitest'

// For the unit tests: a browser's storage, window, page and lock, as far as the modules here use them
export function pretendBrowser(entries: Record<string, string> = {}): void {
  const kept = new Map(Object.entries(entries))
  vi.stubGlobal('window', new EventTarget())
  vi.stubGlobal('document', Object.assign(new EventTarget(), { visibilityState: 'visible' }))
  vi.stubGlobal('navigator', { onLine: true, locks: { request: oneAtATime() } })
  vi.stubGlobal(
    'localStorage',
    new Proxy({} as Storage, {
      get: (_, name) =>
        ({
          getItem: (key: string) => kept.get(key) ?? null,
          setItem: (key: string, value: string) => kept.set(key, value),
          removeItem: (key: string) => kept.delete(key),
        })[name as string],
      ownKeys: () => [...kept.keys()],
      getOwnPropertyDescriptor: (_, key) => (kept.has(key as string) ? { enumerable: true, configurable: true, value: kept.get(key as string) } : undefined),
    }),
  )
}

function oneAtATime() {
  let last: Promise<unknown> = Promise.resolve()
  return (_name: string, work: () => Promise<unknown>) => {
    const next = last.then(work)
    last = next.catch(() => undefined)
    return next
  }
}
