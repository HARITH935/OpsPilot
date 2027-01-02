# Command Center

The public mission-control page (Part B §B11, Phase 12). React 19, strict TypeScript, Vite, Tailwind.

**Steps 12.4-12.5 (this far):** the shell (navigation, "Login with GitHub", who-may-do-what) and the **Overview**: SLO
cards, the service map (React Flow) and requests per second by service (Recharts), from a snapshot of real recorded
numbers. **Step 12.8a:** the **Architecture** page (a React Flow diagram of Part B1: parts marked Built or Planned with
their phase, one arrow per conversation, click a part for what it does and a link to its code; the same parts as a
list below). The data is in `src/lib/architecture.ts`, and a test checks that every Built part's code link points at a
path that exists. **Step 12.6b:** the **Incidents** list (severity, status, services, start, time to recover, the
agent's root cause; a recording shows the injected scenario and the grader's verdict beside the agent's answer). Its
rows open the **incident detail page** (12.6c: summary, the hypotheses with confidence bars and their cited evidence one click away, blast radius, the remediation box with Approve / Reject off until Phase 10, all evidence by source with the exact query, the timeline; it reloads every 5 s while open, [ADR 0029](../docs/adr/0029-the-incident-page-polls-graphql.md)). **Step 12.7 (replay half):** the **Chaos Lab**: a card for each of the 8 scenarios marked `public: true`, with what is
injected and what really breaks; **Replay it** steps through the recorded incident's timeline (one step every 0.6 s, each with
its time after the first alarm), then puts the agent's answer beside the truth. **Break it yourself** (step 12.7, [ADR 0040](../docs/adr/0040-the-live-lab.md)) really breaks the running shop, for anyone
who is logged in, when the live lab is behind the gateway (on the CI cluster, or in [a Codespace](../.devcontainer/README.md)).
Behind any other gateway the button is off and says why. The public page has none: one line leads to what happened when it
was pressed. **Step 12.8b:** the **Evals** page: the
anomaly detector's 7 graded runs and the agent's 6, side by side, with the targets said in words ("target ≥ 8: missed") and
every run linked to the CI run that made it. A table lists every scenario: what really broke, whether the detector alarmed
in its newest run, and how each agent run's answer was graded (wrong answers shown, an escalation's best guess too). Each scenario
was graded once per run, not five times, so the page says what it does not measure yet. **Phase 18:** the **Replay** page,
only in a build that stands beside DeskBasket (see "Beside the shop").

```bash
npm ci && npm run dev      # http://localhost:5173, proxies /api /auth /graphql to the gateway on :8080
npm test                   # Vitest: the logic (auth, roles, routing) as plain functions
npm run lint               # ESLint, strict type-checked rules (no `any`)
npm run build              # tsc --noEmit (strict) + the production bundle in dist/
VITE_REPLAY=true npm run build   # recorded incidents only, no gateway (ADR 0016)
VITE_REPLAY=true VITE_WITH_SHOP=true npm run build   # the public page (npm run build:site in deskbasket/ does it for you)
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
| `src/config.ts` | the four build-time settings (`VITE_GATEWAY_URL`, `VITE_REPLAY`, `VITE_WITH_SHOP`, `VITE_REAL_SHOP`), read in one place; see `.env.example` |
| `src/lib/auth.ts` | `/auth/me` (401 = anonymous, other errors are errors), logout with the CSRF header, `capabilities()` |
| `src/lib/router.ts` | hash routing (`#/incidents`), the page list |
| `src/lib/useViewer.ts` | the hook that asks the gateway who is looking |
| `src/lib/health.ts` | the SLO rules (`statusOf`), the cards (`sloCards`), the map layout by distance from the gateway (`layout`), one edge per pair of services (`mergeLinks`) |
| `src/lib/healthSource.ts` | `HealthSource`, `parseSnapshot` (checks the shape), `recordedSource`, `graphqlSource` (live, 12.2c), `withFallback` |
| `src/lib/useSource.ts` | `watchSource` (first load, then a refresh every `refreshMs`; a failed refresh keeps the last data) and the hook around it; `useHealth.ts` is its Overview-named wrapper |
| `src/lib/incidentDetail.ts` | `parseDetail` (hypotheses, evidence, timeline, plan), `graphqlIncident` / `recordedIncident` / `incidentWithFallback`, `resolveCitations`, `groupBySource`, `alternatives` |
| `src/lib/incidents.ts` | `parseSummary` (checks each row; GraphQL's `INVESTIGATING` and the recording's `investigating` both work), `graphqlIncidents` (live), `recordedIncidents`, `incidentsWithFallback`, `formatDuration` |
| `src/components/` | `Header`, `AccountMenu`, `Banners`, `AccessPanel`; `ServiceMap`, `SloCards`, `TrafficChart`, `Provenance` (the Overview) |

## The Overview's data
The page draws a `HealthSnapshot` (`src/types/health.ts`, shaped like B5.6's `serviceHealth` plus the service links) from a
`HealthSource` (`src/lib/healthSource.ts`). Two sources, same type:
- **Live** (12.2c): `POST /graphql` with `serviceHealth` + `serviceLinks` (the page's own origin: the Vite proxy in dev,
  the gateway in production), asked again every 15 s (Prometheus' scrape interval). The page says "Live".
- **A recording**, `public/recorded/health.json`: real Prometheus and Jaeger answers from the CI run that recorded the
  agent's investigation (9.3), reshaped by `scripts/health_from_recording.py` (nothing invented; `NaN` = no traffic
  becomes `null` = "no data"). Every recording must name its CI run: `parseSnapshot` refuses one that doesn't
  (ADR 0016), and the page says "Recording" with the link.

The GitHub Pages build (`VITE_REPLAY=true`) has no gateway and uses only the recording. Every other build tries live
first; if that fails (no agent behind the gateway, Prometheus down, rate-limited) it shows the recording with the
reason in its note: a recording is never passed off as live. A failing service (beyond p95 300 ms or
5xx 1 %, the agent's rule) turns its box, its card and its bar red, with the words "beyond SLO": colour is never the only signal.

```bash
python3 scripts/health_from_recording.py ../agent/tests/data/investigation-recorded public/recorded/health.json
```

## The Incidents list's data
Same pattern as the Overview: `POST /graphql` with a lean `incidents(first: 50)` query (no evidence or timeline: the
detail page asks for those), refreshed every 10 s; or `public/recorded/incidents.json`, the 18 incidents of the graded
chaos run (agent step 9.6) as the agent concluded them, **wrong answers included** (it got 2 of 12 scenarios right; the
page's label says so). `scripts/incidents_from_results.py` reshapes `agent/results/chaos-2026-12-16/` into it (nothing
invented; the tools' raw output is left out, as GraphQL leaves it out) and adds, per incident, the scenario that was
injected, its ground truth, what the agent named and the grader's verdict. An incident with no scenario is a false alarm
and says so. A live incident has none of these labels: only a recording knows the truth.

```bash
python3 scripts/incidents_from_results.py ../agent/results/chaos-2026-12-16 ../chaos/scenarios \
  public/recorded/incidents.json public/recorded/scenarios.json   # the second file = the Chaos Lab's cards
```

## The Evals page's data
`public/recorded/evals.json`, made by `scripts/evals_from_results.py` from the graded runs committed in the repository
(`grades/grades.json` for the detector, `grades/agent-grades.json` for the agent, each folder's README for the run's link
and commit). Nothing is computed: every number is the grader's own, so a test (`src/lib/evals.test.ts`) can set the
recording beside the committed results and fail if a field was read wrongly. There is no live source until Phase 13's
harness exists, so the page reads the recording in every build.

```bash
python3 scripts/evals_from_results.py \
  --detector ../ml/anomaly-detector/results/model-v1-chaos-2026-12-14 \
  --detector ../agent/results/chaos-2026-12-16 --detector ../agent/results/chaos-2026-12-17 \
  --agent ../agent/results/chaos-2026-12-16 --agent ../agent/results/chaos-2026-12-17 \
  --scenarios ../chaos/scenarios --out public/recorded/evals.json   # a new graded run = one more --detector/--agent
```

## Beside the shop
[DeskBasket](../deskbasket/README.md) is the shop's own website. Where the two stand at one address (`/shop/` and
`/opspilot/`), as on the [public page](https://harith935.github.io/OpsPilot/), this one is built with `VITE_WITH_SHOP=true`: it
opens with the **Replay**, has the dark teal look of the page both share, and makes the pretend shop fail while the recorded
bad version is out. Without the switch the build contains none of that.

On a computer with Docker the shop beside it can be the real one (`make web` in the main folder, which adds
`VITE_REAL_SHOP=true`). A recording can't break or repair that, so the Replay then says which commands do: `make bad-release`
before the start, `make rollback` after the approval.

| File | What it does |
|---|---|
| `src/lib/story.ts` | One recorded bad release (scenario C05, 2026-12-20) as a story: every time, number and quote read out of `public/recorded/incidents.json`. Something missing is an error, never a guess |
| `src/lib/replay.ts` | What shows when. It only remembers when the visitor pressed what, so a reload goes on where it was. Also tells the shop whether the bad version is out |
| `src/lib/bridge.ts` | What the two sites tell each other: a word-for-word copy of the shop's file, and a test compares them |
| `src/lib/shopNews.ts` | Writes down when each piece of the shop's news was read here, on whichever page. The shop shows it as "Seen by OpsPilot" |
| `src/lib/shopStore.ts` | The browser's storage and message channel, as far as this page shares them with the shop |
| `src/pages/Replay.tsx`, `src/components/Tape.tsx`, `src/components/ShopOrders.tsx` | The page: the steps, the twelve minutes to scale, and the visitor's own orders as they arrive. The shop's "See this in OpsPilot" opens it with `?order=…`, and that order is marked |
| `src/beside-the-shop.css` | The look: other values behind Tailwind's colour names, so no page had to change |

The recording says more than the two answers. Before the wrong one, OpsPilot had already seen the new version and the
tripped circuit breaker, and did not use them; the page marks them "seen, not used". The whole story in two tabs is tested in a
browser from the shop's side (`deskbasket/tests/together.spec.ts`).

## Break it yourself
`src/lib/live.ts` asks the Chaos API what is going on (`GET /api/chaos`, every 5 s) and starts a fault
(`POST /api/chaos/runs`). The rules are the server's (login, one fault at a time, one start per person every 10 minutes);
the page says in words what it answered. `LiveRunPanel` shows the run to everybody as five steps. Whoever pressed the button is
taken to the incident as soon as the agent has one with an alarm since the fault went in.

**The browser test** (`live/break-it.live.ts`, Playwright, in the Chrome that is installed) plays the whole story: locked
without a login, broken by a visitor, the live incident, a wrong plan rejected and the right one approved by an admin on the
page, the shop repaired, a second start too soon refused.

```bash
npm run test:live      # against a stand-in for the gateway, the lab and the agent (live/stand-in.ts): a minute, no cluster
```

`live/pages.live.ts` opens every page on a laptop's and on a phone's screen: live data, nothing wider than the screen, no
file missing, no script refused.

`ci-dashboard` runs both on every pull request. The `chaos` workflow's "live" button plays the story on the real cluster, and
the `k8s` workflow opens the pages there (`LIVE_PAGE=http://localhost`: the cluster's own page); both keep their pictures as
an artifact.

## On the cluster
The image ([Dockerfile](Dockerfile)) holds the built files and a small Python server that hands them out
([server/main.py](server/main.py)): an unchanging file for a year, everything else asked for again each time, and with every
file the two security headers of [server/headers.json](server/headers.json). `vite preview`, which the browser tests use, sends
the same headers. The chart is [deploy/helm/dashboard](../deploy/helm/dashboard/); why it is built this way:
[ADR 0041](../docs/adr/0041-the-command-center-on-the-cluster.md).

```bash
cd server && uv sync && uv run pytest              # its tests
PAGE_DIR=../dist PORT=9300 uv run python main.py   # the built page on http://localhost:9300 (no data: that is the gateway's)
```

## Decisions worth knowing
- **Hash routing, no router library.** Everything after `#` stays in the browser, which suits GitHub Pages (no rewrites);
  React Router is not in the agreed stack. Revisit if a page needs nested layouts.
- **Hidden buttons are not security.** `capabilities()` decides what to *show*; the gateway checks the token on every request.
- **Tests without a browser, and one with.** The logic takes `fetch` as an argument, so its tests pass a fake. No jsdom /
  Testing Library (not in the stack). What needs a real page (logins, redirects, two people at once) is the browser test above.
- **TypeScript is pinned to 6.0.x**: `typescript-eslint` doesn't support 7 yet (its range is `<6.1`).
- **Vite 8 runs one dev server per project** (`vite:command-lock`); stop one before starting another.
- **Merged edges in the map.** The saga's services call each other both ways; two arrows between the same boxes draw on top of each other, so a pair is one double arrow with the calls added up.
- **Bundle size.** React Flow and Recharts make the JavaScript ~890 kB (270 kB gzipped); Vite warns. Splitting the Overview into its own chunk is a later, cheap change.
