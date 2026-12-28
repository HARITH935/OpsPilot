import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// What the shop is made of is decided (docs/adr/0042): ten colours, one font, a short list of libraries. A look drifts one
// "just this once" at a time, so these rules are tests.
const ROOT = join(import.meta.dirname, '..')
const read = (path: string): string => readFileSync(join(ROOT, path), 'utf8')

const sources = readdirSync(join(ROOT, 'src'), { recursive: true, encoding: 'utf8' })
  .filter((name) => /\.tsx?$/.test(name) && !name.includes('.test.'))
  .map((name) => ({ name, text: read(join('src', name)) }))
const styles = read('src/styles.css')

const PALETTE = {
  white: '#FFFFFF',
  'mist-tint': '#EFF7F8',
  abyss: '#003135',
  'deep-teal': '#024950',
  rust: '#964734',
  lagoon: '#0FA4AF',
  'mist-blue': '#AFDDE5',
  muted: '#4B6A6F',
  edge: '#6B8B90',
  line: '#D3E6E9',
  'rust-tint': '#FAEEEA',
}
const HEX = /#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})\b/gi

describe('the colours', () => {
  it('are these, and Tailwind\'s own are switched off', () => {
    const defined = [...styles.matchAll(/--color-([a-z-]+): (#[0-9A-F]{6});/g)].map(([, name, hex]) => [name, hex])
    expect(Object.fromEntries(defined)).toEqual(PALETTE)
    expect(styles).toContain('--color-*: initial;')
  })

  it('are written down once: everything else uses their names', () => {
    const elsewhere = sources.filter(({ text }) => text.match(HEX) !== null || /\b(?:rgba?|hsla?|oklch|oklab)\(/.test(text)).map(({ name }) => name)
    expect(elsewhere).toEqual([])
    const files = [read('public/mark.svg'), read('index.html'), read('shop/index.html')].join('\n') // these can't use names
    const known = Object.values<string>(PALETTE)
    expect([...files.matchAll(HEX)].map(([hex]) => hex.toUpperCase()).filter((hex) => !known.includes(hex))).toEqual([])
  })

  it('leave no default shadcn colour behind', () => {
    const names = 'background|foreground|card|popover|primary|secondary|muted-foreground|accent|destructive|input|ring|sidebar|chart-\\d'
    const leftover = new RegExp(`\\b(?:bg|text|border|ring|outline|fill|stroke|from|via|to)-(?:${names})\\b|\\bdark:`)
    expect(sources.filter(({ text }) => leftover.test(text)).map(({ name }) => name)).toEqual([])
  })
})

describe('the font', () => {
  it('is one file of our own, with its licence beside it', () => {
    expect([...styles.matchAll(/url\("([^"]+)"\)/g)].map(([, address]) => address)).toEqual(['./fonts/manrope-latin.woff2'])
    expect(readFileSync(join(ROOT, 'src/fonts/manrope-latin.woff2')).subarray(0, 4).toString()).toBe('wOF2')
    expect(read('src/fonts/OFL.txt')).toContain('SIL OPEN FONT LICENSE Version 1.1')
  })
})

describe('the pages', () => {
  it('get what they show from src/data, never straight from the browser or the network', () => {
    const pages = sources.filter(({ name }) => /^(shop|first|components)\//.test(name))
    expect(pages.length).toBeGreaterThan(20)
    expect(pages.filter(({ text }) => /localStorage|sessionStorage|\bfetch\(|XMLHttpRequest|BroadcastChannel/.test(text)).map(({ name }) => name)).toEqual([])
  })
})

describe('the libraries', () => {
  const { dependencies, devDependencies } = JSON.parse(read('package.json')) as Record<string, Record<string, string>>

  it('that ship are on the list', () => {
    const allowed = /^(react|react-dom|gsap|lucide-react|recharts|sonner|clsx|tailwind-merge|class-variance-authority|@radix-ui\/.+)$/
    expect(Object.keys(dependencies ?? {}).filter((name) => !allowed.test(name))).toEqual([])
  })

  it('that only build and test it are too', () => {
    const allowed = /^(vite|@vitejs\/plugin-react|tailwindcss|@tailwindcss\/vite|typescript|vitest|@playwright\/test|axe-core|globals|(typescript-)?eslint(-plugin-react-hooks)?|@eslint\/js|@types\/(node|react|react-dom))$/
    expect(Object.keys(devDependencies ?? {}).filter((name) => !allowed.test(name))).toEqual([])
  })

  it('are the only ones the pages use, none that merely came along with another', () => {
    const used = sources.flatMap(({ text }) => [...text.matchAll(/from '([^'.][^']*)'/g)].map(([, name = '']) => name))
    const packages = used.map((name) => name.split('/').slice(0, name.startsWith('@') ? 2 : 1).join('/'))
    expect(packages.filter((name) => !(name in (dependencies ?? {})))).toEqual([])
  })
})
