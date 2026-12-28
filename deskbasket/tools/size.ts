import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { gzipSync } from 'node:zlib'

// How much JavaScript a visitor downloads before the shop shows (gzip): the scripts shop/index.html names, and those they
// name in turn. What a page loads later, when it needs it, doesn't count. Usage: node tools/size.ts dist/demo dist/live
const LIMIT = 200 // KB

for (const folder of process.argv.slice(2)) {
  const page = join(folder, 'shop/index.html')
  const names = [...readFileSync(page, 'utf8').matchAll(/(?:src|href)="([^"]+\.js)"/g)].map((match) => join(dirname(page), match[1] ?? ''))
  if (names.length === 0) throw new Error(`${page} names no script: build it first`)
  const kilobytes = names.reduce((sum, name) => sum + gzipSync(readFileSync(name)).length / 1000, 0)
  console.log(`${folder}: ${kilobytes.toFixed(1)} KB of JavaScript (gzip) in ${String(names.length)} files, at most ${String(LIMIT)}`)
  if (kilobytes > LIMIT) process.exitCode = 1
}
