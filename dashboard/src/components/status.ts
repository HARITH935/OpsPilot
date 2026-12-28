import type { HealthStatus } from '../types/health'

// One place for what each status looks like. Colour is never the only signal: every use also writes the words.
export const STATUS_WORDS: Record<HealthStatus, string> = {
  healthy: 'within SLO',
  failing: 'beyond SLO',
  unknown: 'no data',
}

export const STATUS_COLOURS: Record<HealthStatus, { fill: string; border: string; text: string }> = {
  healthy: { fill: '#052e2b', border: '#34d399', text: '#a7f3d0' },
  failing: { fill: '#3f0d1a', border: '#fb7185', text: '#fecdd3' },
  unknown: { fill: 'var(--color-slate-800)', border: 'var(--color-slate-500)', text: 'var(--color-slate-300)' },
}
