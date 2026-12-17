# ADR 0025 — The incident history API: a read model in the agent, GraphQL on top

- **Status:** Accepted (Harith, 2026-12-15: "ok" to the plan: the agent's summary table + GraphQL first, the gateway
  route as its own step 12.2b)
- **Date:** 2026-12-15
- **Changes:** Part B §B5.6 (where the list's data comes from, what the schema leaves out); `agent_incidents` gets
  summary columns (§B5.5's tables)

## Context
B5.6 asks for a read-only GraphQL API on the agent: `incidents(filter, first, after)` with cursor pagination (max 50),
`incident(id)`, `serviceHealth`, a DataLoader for nested fields, and guards against queries made to be expensive.
The only record of an incident is its LangGraph **checkpoint**: one serialized state per step. A list of incidents
filtered by status, severity, service and time cannot be answered from checkpoints without opening every one.

## Decision
1. **A read model: one summary row per incident in `agent_incidents`** (status, severity, services, root cause,
   resolved time, updated time), written by the consumer after every step from the state the graph just returned
   (`Store.record`). The list and its filters are one indexed query; the checkpoint is opened only for the details a
   query asks for. Added with `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, so a pod upgraded from 9.x keeps its table.
   A redelivered alert (the duplicate path) rewrites the row from the checkpoint, which repairs a row a crash left
   stale: the checkpoint stays the truth, the row is a copy.
2. **Cursor pagination over `(first_alert_at, incident_id)`, newest first** (keyset, not `OFFSET`): a page never
   repeats or skips an incident when a new one arrives between two requests. The cursor is opaque base64; a forged one
   is refused as "invalid cursor". `first` is 1–50.
3. **Strawberry GraphQL** (the stack's choice) mounted at `/graphql`: queries only (no mutation, no subscription),
   no GraphiQL page, no queries through GET (a GET is what a cache, a prefetch or a link can trigger). A **DataLoader**
   reads each incident's checkpoint once per request however many fields ask (evidence, hypotheses, plan ...), a
   few at a time (the connection pool has 4 connections and the consumer needs some).
4. **Guards:** depth 6, 10 aliases, 1000 tokens (Strawberry's own extensions), pages of at most 50, and **unexpected
   errors are masked** ("Unexpected error."): a visitor never reads a connection string. Only `PublicError` (bad
   argument, health unavailable) shows its message. Today's schema has no type that contains itself, so no query can
   reach depth 6; the limit is for the day one is added.
5. **`Evidence.detail` is not in the schema.** It holds the tools' raw answers (log lines, pod output): whatever a
   service printed. The dashboard shows the one-line summary and the exact query (anyone can run it again).
   (The existing REST `GET /api/incidents/{id}` still returns it: a finding for the gateway step, 12.2b.)
6. **`serviceHealth` / `serviceLinks` read Prometheus and Jaeger directly over HTTP** with the investigation's own SLO
   PromQL (`app/health.py`), not through the MCP servers (those start per alert; the dashboard asks every few
   seconds). "No data" is `null`, never 0. Without `PROMETHEUS_URL` and `JAEGER_URL` the two fields say so.
7. **Authorization:** anonymous may read (B5.6). Rate limiting and the route are the gateway's (12.2b); until then the
   agent's `/graphql` is reachable only inside the cluster.

## Consequences
- Every incident a pod recorded before 12.2 lists as "open" with no severity until its next step rewrites the row.
- The summary row can lag the checkpoint by one step if the pod dies between the two writes (repaired on redelivery).
- Cache (12.3) goes in front of these resolvers; the version-key invalidation hooks into `Store.record`.
- Postgres SQL is proven by CI's `python-agent` job (service container), not on the laptop.

## Addendum 1 (12.6a): the row really is written after every step
Decision 1 said the row is written "after every step", but the consumer wrote it once, after the whole investigation
(`run_alert` returned). `assign()` had already inserted the row, so without a cache the list showed a new incident at
once, with no severity until the end. With 12.3's cache it was worse: the page cached just before the alert stayed
until its TTL, hiding the incident for the whole investigation (seconds, minutes with the model). Found by 12.3b's first
cluster run. Now `run_alert(..., on_progress=)` streams the state after each graph step and the consumer calls
`store.record` + `cache.incident_changed` for each, and `incident_changed` also right after `assign()`. The streamed state is
used, not a re-read of the checkpoint: LangGraph writes checkpoints in the background, so a read right after a step can show
the step before (found by a test). Cost: about one row write and two Redis calls per graph step (8-12 per alert).
