import type { ReactNode } from 'react'

// A page that has nothing to list: what is the case, and what to do now
export function Notice({ title, body, children }: { title: string; body?: string; children?: ReactNode }) {
  return (
    <section className="max-w-[560px] py-6 sm:py-12">
      <h1 className="text-title lg:text-title-wide">{title}</h1>
      {body !== undefined && <p className="mt-3 text-muted">{body}</p>}
      <div className="mt-6 flex flex-wrap gap-3">{children}</div>
    </section>
  )
}
