import { forget, useStored, write } from './storage'

// Recruiter mode: the shop also shows what OpsPilot is told. Off for everybody who hasn't asked for it: then it is a shop
// like any other, and says nothing about what goes on behind it
const NAME = 'recruiter'

export const useRecruiter = (): boolean => useStored(NAME, (stored) => stored === true)
export function setRecruiter(on: boolean): void {
  if (on) write(NAME, true)
  else forget(NAME)
}
