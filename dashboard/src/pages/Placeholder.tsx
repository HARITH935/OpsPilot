import { PAGES, type PageId } from '../lib/router'

// A page that exists in the navigation but is built in a later step of Phase 12 (the step number is shown, so nobody
// mistakes it for a broken page).
export function Placeholder({ id }: { id: PageId }) {
  const page = PAGES.find((p) => p.id === id)
  if (!page) return null
  return (
    <div>
      <h1 className="text-2xl font-semibold text-white">{page.label}</h1>
      <p className="mt-2 max-w-2xl text-slate-400">{page.blurb}</p>
      <p className="mt-4 inline-block rounded border border-dashed border-slate-700 px-3 py-1 text-sm text-slate-500">
        Not built yet - Phase 12, step {page.step}
      </p>
    </div>
  )
}
