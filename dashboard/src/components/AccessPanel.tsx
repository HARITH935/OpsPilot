import { capabilities } from '../lib/auth'
import type { Viewer } from '../types/auth'

const ROWS = [
  { key: 'read', label: 'Read incidents, evidence and the service map', needs: 'anyone' },
  { key: 'breakIt', label: 'Break it yourself (Chaos Lab)', needs: 'a GitHub login' },
  { key: 'approve', label: 'Approve or reject a remediation', needs: 'an admin login' },
] as const

// Role-based UI in one place: what this visitor may do. The buttons of later pages read the same `capabilities`.
export function AccessPanel({ viewer }: { viewer: Viewer }) {
  const can = capabilities(viewer)
  return (
    <section aria-labelledby="access-title" className="mt-8 rounded-lg border border-slate-800 bg-slate-900 p-5">
      <h2 id="access-title" className="text-sm font-semibold uppercase tracking-wide text-slate-400">
        Your access
      </h2>
      <ul className="mt-3 space-y-2">
        {ROWS.map((row) => (
          <li key={row.key} className="flex items-center justify-between gap-4 text-sm">
            <span className="text-slate-200">{row.label}</span>
            {can[row.key] ? (
              <span className="text-emerald-300">allowed</span>
            ) : (
              <span className="text-slate-500">needs {row.needs}</span>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
