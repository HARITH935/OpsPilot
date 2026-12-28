import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, it } from 'vitest'

// The contract itself is tested in the shop (deskbasket/src/shared/bridge.test.ts)
it('the shop and OpsPilot have the same contract, word for word', () => {
  const read = (path: string) => readFileSync(join(__dirname, path), 'utf8')
  expect(read('bridge.ts')).toBe(read('../../../deskbasket/src/shared/bridge.ts'))
})
