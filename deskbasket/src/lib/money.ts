// Money is added up in whole cents. In dollars, 0.1 + 0.2 is 0.30000000000000004.
export const toCents = (dollars: number): number => Math.round(dollars * 100)

const format = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
export const showCents = (cents: number): string => format.format(cents / 100)
export const showPrice = (dollars: number): string => showCents(toCents(dollars))
