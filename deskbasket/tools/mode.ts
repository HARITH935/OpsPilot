import type { ShopMode } from '../src/shared/types.ts'

// The shop is built for one of two modes. No default on purpose: a build that guessed could sell pretend products as real
// ones, or send a visitor's order to a backend that isn't there.
export function readMode(setting: string | undefined): ShopMode {
  if (setting === 'demo' || setting === 'live') return setting
  const what = setting === undefined || setting === '' ? 'missing' : `"${setting}"`
  throw new Error(`VITE_DESKBASKET_MODE must be "demo" or "live", and it is ${what}. Use npm run build:demo or npm run build:live.`)
}
