import { PAGES, type PageId } from '../lib/router'
import type { Viewer } from '../types/auth'
import { AccountMenu } from './AccountMenu'

export function Header({ page, viewer, onLogout }: { page: PageId; viewer: Viewer; onLogout: () => void }) {
  return (
    <header className="border-b border-slate-800 bg-slate-900">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-6 px-6 py-3">
        <div className="flex items-center gap-8">
          <a href="#/" className="text-lg font-semibold tracking-tight text-white">
            OpsPilot <span className="font-normal text-slate-400">Command Center</span>
          </a>
          <nav aria-label="Pages" className="flex gap-1">
            {PAGES.map((p) => (
              <a
                key={p.id}
                href={`#/${p.id}`}
                aria-current={p.id === page ? 'page' : undefined}
                className={`rounded-md px-3 py-1.5 text-sm ${
                  p.id === page ? 'bg-slate-800 text-white' : 'text-slate-400 hover:text-slate-100'
                }`}
              >
                {p.label}
              </a>
            ))}
          </nav>
        </div>
        <AccountMenu viewer={viewer} onLogout={onLogout} />
      </div>
    </header>
  )
}
