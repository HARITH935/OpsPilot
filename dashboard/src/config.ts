// The build-time settings (see .env.example). Read in one place so the rest of the code never touches import.meta.env.

// Recorded incidents only, no gateway, no login: the public page (ADR 0016)
export const REPLAY_MODE = import.meta.env.VITE_REPLAY === 'true'

// DeskBasket, the shop, stands beside this page (at ../shop/): then the replay that is connected to it comes first, in the
// look both share (Phase 18). So it is on the public page (Phase 20), and not on the cluster, where the real shop runs
export const WITH_SHOP = import.meta.env.VITE_WITH_SHOP === 'true'

// …and that shop has the real backend behind it (`make web`, Phase 22): a replay can't break or repair it, two commands do
export const REAL_SHOP = import.meta.env.VITE_REAL_SHOP === 'true'

// Where the gateway lives. '' = the page's own origin (production, served behind the gateway).
// In `npm run dev` the page is on :5173 and the gateway on :8080, so the login link needs the full address.
export const GATEWAY_URL: string =
  import.meta.env.VITE_GATEWAY_URL ?? (import.meta.env.DEV ? 'http://localhost:8080' : '')

// The repository the Architecture page links to
export const REPO_URL = 'https://github.com/HARITH935/OpsPilot'
