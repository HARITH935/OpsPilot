import { GATEWAY_URL, REPLAY_MODE } from '../config'
import { displayName, highestRole, loginUrl } from '../lib/auth'
import type { Viewer } from '../types/auth'

const ROLE_STYLE = {
  ADMIN: 'bg-amber-400/15 text-amber-300 ring-amber-400/30',
  ENGINEER: 'bg-sky-400/15 text-sky-300 ring-sky-400/30',
  VIEWER: 'bg-slate-400/15 text-slate-300 ring-slate-400/30',
} as const

// The top-right corner: "Login with GitHub" for a visitor, name + role + Logout for someone logged in.
export function AccountMenu({ viewer, onLogout }: { viewer: Viewer; onLogout: () => void }) {
  switch (viewer.status) {
    case 'loading':
      return <span className="text-sm text-slate-500">…</span>
    case 'error':
      // A plain-words message; the technical reason is in the tooltip
      return (
        <span className="text-sm text-rose-300" title={viewer.message}>
          Gateway unreachable
        </span>
      )
    case 'anonymous':
      // The public Pages build has no gateway to log in to (ADR 0016)
      if (REPLAY_MODE) return <span className="text-sm text-slate-400">Read-only replay</span>
      return (
        <a
          href={loginUrl(GATEWAY_URL)}
          className="rounded-md bg-slate-100 px-3 py-1.5 text-sm font-medium text-slate-900 hover:bg-white"
        >
          Login with GitHub
        </a>
      )
    case 'user': {
      const role = highestRole(viewer.me)
      return (
        <div className="flex items-center gap-3">
          <span className="text-sm text-slate-200">{displayName(viewer.me)}</span>
          <span className={`rounded px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${ROLE_STYLE[role]}`}>{role}</span>
          <button
            type="button"
            onClick={onLogout}
            className="rounded-md border border-slate-600 px-3 py-1.5 text-sm text-slate-200 hover:bg-slate-800"
          >
            Logout
          </button>
        </div>
      )
    }
  }
}
