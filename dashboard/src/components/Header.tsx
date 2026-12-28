import { PAGES, type PageId } from '../lib/router'
import type { Viewer } from '../types/auth'
import { AccountMenu } from './AccountMenu'

export function Header({ page, viewer, onLogout }: { page: PageId; viewer: Viewer; onLogout: () => void }) {
  return (
    <header className="border-b border-slate-800 bg-slate-900">
      {/* Wraps on a phone: in one row the menu is wider than the screen, and every page scrolled sideways */}
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-6 py-3">
        <div className="flex flex-wrap items-center gap-x-8 gap-y-2">
          <a href="#/" className="text-lg font-semibold tracking-tight text-white">
            OpsPilot <span className="font-normal text-slate-400">Command Center</span>
          </a>
          <nav aria-label="Pages" className="-ml-3 flex flex-wrap gap-1 sm:ml-0">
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
