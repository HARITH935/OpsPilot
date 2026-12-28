import { forget, read, useStored, write } from '../storage'
import { NEXT_RESULTS, type NextResult } from './engine'

// What the test page (#/test-controls) asks of the next order, so that every message of the shop can be seen. It counts
// for one order. Nobody else sets it: without the test page, every pretend order is a normal one.
const NAME = 'nextResult'

const asResult = (stored: unknown): NextResult => NEXT_RESULTS.find((each) => each === stored) ?? 'normal'

export const useNextResult = (): NextResult => useStored(NAME, asResult)
export const setNextResult = (result: NextResult): void => {
  write(NAME, result)
}

export function takeNextResult(): NextResult {
  const result = read(NAME, asResult)
  if (result !== 'normal') forget(NAME)
  return result
}
