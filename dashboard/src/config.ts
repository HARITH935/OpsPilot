// The build-time settings (see .env.example). Read in one place so the rest of the code never touches import.meta.env.

// Public GitHub Pages build: recorded incidents only, no gateway, no login (ADR 0016)
export const REPLAY_MODE = import.meta.env.VITE_REPLAY === 'true'

// Where the gateway lives. '' = the page's own origin (production, served behind the gateway).
// In `npm run dev` the page is on :5173 and the gateway on :8080, so the login link needs the full address.
export const GATEWAY_URL: string =
  import.meta.env.VITE_GATEWAY_URL ?? (import.meta.env.DEV ? 'http://localhost:8080' : '')

// The repository the Architecture page links to
export const REPO_URL = 'https://github.com/HARITH935/OpsPilot'
