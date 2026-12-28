// Times as the visitor's own clock shows them; the shop's language is American English, like its prices
const clock = new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit', second: '2-digit' })
const day = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })

export const showClock = (iso: string): string => clock.format(new Date(iso)) // 4:32:05 PM
export const showDay = (iso: string): string => day.format(new Date(iso)) // Dec 28, 4:32 PM
export const showSeconds = (from: string, to: string): string => `${((Date.parse(to) - Date.parse(from)) / 1000).toFixed(1)} s` // 4.5 s
