# ADR 0020 — Faults in the schema: repeatable migrations behind a flag, and a shop with history

- **Status:** Accepted (Harith, 2026-12-09: Flyway + a chaos flag for C03; "make C06 bite"). The history as a
  setting of its own, rather than part of C03's fault, was proposed in the same step (see Decision 2).
- **Date:** 2026-12-09

## Context
Two scenarios of Part B §B6 depend on the database, and neither works with the tools of ADR 0018 alone:

- **C03 "migration drops `orders(status, created_at)` index".** Dropping it is easy, but undoing it isn't. A rollback
  of the Deployment doesn't touch the database. A one-off migration (`V…__drop_index.sql`) can't be undone by Flyway,
  and the old image would then refuse to start ("applied migration not found locally").
- **A missing index only hurts on a big table.** CI's shop has a few thousand orders. Postgres reads them all in
  about a millisecond, with or without the index.
- **C06 "Hikari max pool = 2 under load" didn't hurt** (PR #80, two runs). At 15 shoppers order-service got 1.1
  orders/s, POST /api/orders had a p95 of 48 ms, and nothing failed. Each transaction lasts a few milliseconds, so
  2 connections were plenty. The signal passed on one slow wait from a new pod. The timer's maximum also stayed
  frozen for 150 s, both times, although it should fade after 2 minutes.
- **Only the services' own pods may reach Postgres** (ADR 0014, `deploy/helm/postgres/templates/network-policy.yaml`).

## Decision
1. **Schema faults are repeatable migrations driven by a setting.** A repeatable migration (`R__…sql`) runs again
   whenever its text changes. Flyway fills in placeholders before it compares, which is how its own
   `${flyway:timestamp}` trick works. So a setting written into the script makes Flyway re-run it whenever that
   setting changes:
   - `R__chaos_missing_index.sql`: `CHAOS_MISSING_INDEX=true` (bound as `chaos.missing-index`) → `DROP INDEX`.
     False → `CREATE INDEX IF NOT EXISTS`: a no-op normally, the repair after a rollback.
   - Turned on like every other fault (ADR 0018 §3): an env var on the Deployment → a new revision → the migration
     runs at startup. A rollback brings the old value back, so the migration runs again and restores the index.
     ROLLBACK_DEPLOYMENT really fixes it, and a CODE_FIX_PR (a migration re-creating the index) does too.
   - The flag is also in `ChaosProperties`: Spring checks it (`maybe` stops the startup), a WARN says it is on,
     and the SQL accepts the same words as Spring (`true`, `on`, `yes`, `1`).
2. **The history is a setting, not a fault.** `R__order_history_seed.sql` adds `ORDER_HISTORY_SEED` old, finished
   orders (0 to 1,000,000; customer `history-seed`, no items, one every 100 s going back). Each run first removes
   the previous seed. Default 0 everywhere; the chaos cluster sets it (step 7.4d).
   - Why separate from C03: if one flag added 300k rows *and* dropped the index, the slowdown would have two causes,
     and the agent's "missing index" answer would be graded against a muddled fault. With the history already
     there, each fault changes exactly one thing.
   - That also gives C06 its teeth: every order-list page counts all matching orders (`Page` runs `count(*)`), so
     with history a list request holds its connection for tens of milliseconds instead of one.
3. **C06 gets its own load mix** (step 7.4d). Queueing maths: with ~30 ms per list request, 2 connections run out
   only above ~30 list requests a second, far more than the normal mix sends (~1/s). The front door allows it (3 demo
   users × 20 req/s). So a scenario will be able to ask Locust for an order-history-heavy mix. The pool of 10
   copes with that load, a pool of 2 does not: that difference is the fault.

## Consequences
- No new access to the database, no new tools: Flyway and the env-var pattern we already have.
- `flyway_schema_history` gets a new row each time a flag flips. That is evidence for the agent (Phase 9): "the
  index was dropped by a migration at 10:42".
- A pod with the history seed takes a few seconds longer to start (an insert of 300k rows; the startup probe allows
  300 s). Changing the number deletes and re-inserts the seed, leaving dead rows for autovacuum.
- The seed orders show up in `GET /api/orders` lists. They are marked (`history-seed`) and have no items.
- Tested against a real Postgres (`ChaosMigrationsTest`: on, off, rollback, replace, bad values) and through Spring
  (`ChaosMigrationSettingsTest`: the env vars reach Flyway).

## Alternatives considered
- **A chaos-only Flyway location with a `V…__drop_index.sql`.** Can't be undone by a rollback: Flyway has applied it,
  and the old image's Flyway would then refuse to start.
- **SQL from a chaos pod** (psql with order-service's credentials). Needs a new hole in Postgres' NetworkPolicy and
  database credentials in the runner, and changes the database from outside the application.
- **Simulating the slow query in code** (a flag that makes the query avoid the index). Smallest, but not a real
  missing index: the agent would be graded against a fake.
- **Leaving C06 as it is, or calling it "latent"** (the pool size as the signal). It would pass, but no detector or
  agent would ever see a problem: the scenario would teach nothing.
