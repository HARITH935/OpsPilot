const LETTERS_AND_DIGITS = 'abcdefghijklmnopqrstuvwxyz0123456789'

// Not crypto.randomUUID(): browsers have that only on https and on localhost, and a shop at home may be neither
export const randomText = (length: number, from = LETTERS_AND_DIGITS): string =>
  Array.from(crypto.getRandomValues(new Uint32Array(length)), (number) => from[number % from.length]).join('')
