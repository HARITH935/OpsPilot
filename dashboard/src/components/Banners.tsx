import { REPLAY_MODE } from '../config'
import { loginFailed } from '../lib/auth'

// ADR 0016: the public page may never imply that a live system is being watched.
export function Banners() {
  return (
    <>
      {REPLAY_MODE && (
        <aside aria-label="About this page" className="border-b border-amber-400/30 bg-amber-400/10 px-6 py-2 text-center text-sm text-amber-200">
          Recording: everything here is replayed from incidents captured in real CI runs. No live system is being watched.
        </aside>
      )}
      {loginFailed(window.location.search) && (
        <div role="alert" className="border-b border-rose-400/30 bg-rose-400/10 px-6 py-2 text-center text-sm text-rose-200">
          GitHub login failed. Try again, or keep browsing read-only.
        </div>
      )}
    </>
  )
}
