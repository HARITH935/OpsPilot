# Command Center

The public mission-control page (Part B §B11, Phase 12). React 19, strict TypeScript, Vite, Tailwind.

**Step 12.4 (this far):** the shell: navigation, "Login with GitHub", who-may-do-what. The five pages are placeholders
that name the step that fills them (Overview 12.5, Incidents 12.6, Chaos Lab 12.7, Evals + Architecture 12.8).

```bash
npm ci && npm run dev      # http://localhost:5173, proxies /api /auth /graphql to the gateway on :8080
npm test                   # Vitest: the logic (auth, roles, routing) as plain functions
npm run lint               # ESLint, strict type-checked rules (no `any`)
npm run build              # tsc --noEmit (strict) + the production bundle in dist/
VITE_REPLAY=true npm run build   # the public GitHub Pages build (ADR 0016)
```

## Log in locally
Start the gateway as in the root `CLAUDE.md` with `GITHUB_LOGIN_ENABLED=true`, `GITHUB_CLIENT_ID`,
`GITHUB_CLIENT_SECRET`, `ADMIN_GITHUB_LOGINS` **and `LOGIN_SUCCESS_URL=http://localhost:5173/`**, then open
http://localhost:5173 and click "Login with GitHub". Without a gateway the page shows "Gateway unreachable"; without
the login switched on, "Login with GitHub" leads to a 404 from the gateway.

## How it fits together
| File | What it does |
|---|---|
| `vite.config.ts` | dev proxy to the gateway (one origin: no CORS, the `HttpOnly` cookie works), relative `base` for GitHub Pages |
| `src/config.ts` | the two build-time settings (`VITE_GATEWAY_URL`, `VITE_REPLAY`), read in one place; see `.env.example` |
| `src/lib/auth.ts` | `/auth/me` (401 = anonymous, other errors are errors), logout with the CSRF header, `capabilities()` |
| `src/lib/router.ts` | hash routing (`#/incidents`), the page list |
| `src/lib/useViewer.ts` | the hook that asks the gateway who is looking |
| `src/components/` | `Header`, `AccountMenu` (login / name + role + logout), `Banners` (replay, failed login), `AccessPanel` |

## Decisions worth knowing
- **Hash routing, no router library.** Everything after `#` stays in the browser, which suits GitHub Pages (no rewrites);
  React Router is not in the agreed stack. Revisit if a page needs nested layouts.
- **Hidden buttons are not security.** `capabilities()` decides what to *show*; the gateway checks the token on every request.
- **Tests without a browser.** The logic takes `fetch` as an argument, so tests pass a fake. No jsdom / Testing Library
  (not in the stack); component rendering was checked in headless Chrome for this step.
- **TypeScript is pinned to 6.0.x**: `typescript-eslint` doesn't support 7 yet (its range is `<6.1`).
- **Vite 8 runs one dev server per project** (`vite:command-lock`); stop one before starting another.
