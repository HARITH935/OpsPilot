# ADR 0027 — The control-plane cache: GraphQL's answers in a Redis of their own

- **Status:** Accepted (Harith, 2026-12-17: "go", on 12.3 as Part B §B5.7 specifies it; the points below that differ
  from the sketch are mine and were not asked about separately)
- **Date:** 2026-12-17
- **Changes:** Part B §B5.7 (the cache's keys: one entry for the whole service health; a second entry per incident for
  its list row; one more check against a race), §B3 (the cache metrics also come from the agent)

## Context
The Command Center asks the agent's GraphQL API for the incident list, one incident and the shop's health, over and
over: a page reload, several visitors, a refresh every 15 s. Each answer costs Postgres reads (a list page; one
checkpoint per incident asked for details) or Prometheus + Jaeger calls (health). Part B §B5.7 puts a Redis of its own
in front of them: **its own**, so that chaos C09 (the data-plane Redis down) cannot blind the dashboard.

## Decision
1. **Cache-aside in the GraphQL resolvers**, `redis-py` (asynchronous, as the resolvers are). The schema doesn't change,
   and a query answers the same with the cache, without it and with Redis down (a test runs the same queries all three
   ways and compares).

   | Entry | Key | TTL |
   |---|---|---|
   | service health + links | `metrics:health` | 15 s (Prometheus' scrape interval) |
   | a page of the incident list | `incidents:list:v<N>:<hash of filter, page size, cursor>` | 60 s |
   | an incident's checkpoint | `incident:<id>` | 300 s |
   | an incident's list row | `incident:<id>:summary` | 300 s |

   **Differs from the sketch:** B5.7 names `metrics:health:<service>`; the reader makes one Prometheus + Jaeger read for
   all services at once, and `serviceHealth` and `serviceLinks` need that same read, so one entry holds both. A
   per-service key would only multiply the lookups. The row of `incident(id)` is cached under its own key because it
   is not the checkpoint (one indexed query against one checkpoint read).
2. **Invalidation by the consumer, after the write.** Each time the consumer writes an incident's row
   (`Handler._record`, new alert, joined alert and the repair of a redelivered one), it does `INCR incidents:list:ver`
   and `DEL incident:<id> incident:<id>:summary`. Old list pages are never read again (their key has the old version)
   and expire by TTL: no `SCAN`, no `KEYS`. The consumer's thread has no event loop, so it uses a small synchronous
   client of the same library.
3. **Races:** a read that started before a write must not store its old answer after the write's invalidation (it would
   then live for the whole TTL). The list is safe by construction (its key carries the version read first). The
   per-incident entries check the list version again before storing and don't store if it moved (`watch_writes`).
   Cost: a write to any incident makes concurrent reads of other incidents skip storing once. A test runs the sequence
   and shows what happens without the check.
4. **Fail-open.** Redis down, slow or answering nonsense never fails a query: the real source is read, and
   `cache_errors_total{cache,operation}` counts it. Timeouts are short (0.25 s to connect, 0.5 s per call), and the
   client's own retries are **off**: redis-py 8 retries a refused connection three times with growing pauses, about five
   seconds in all, so an outage would have slowed every query (a test against a closed port found this). Instead, after
   an error the cache pauses for 5 s and reads go straight to the source. A *failed invalidation* pauses reads for 300 s
   (the longest TTL): every entry written before it has expired by then, so nobody is served what the missing `DEL`
   should have removed.
5. **Not cached:** failures (a `HealthUnavailable` is asked again on the next request), "no such incident" (random ids
   must not fill Redis), and the tools' raw output (`Evidence.detail`, up to 4 KB per item): GraphQL never serves it, so
   the cached checkpoint is written without it.
6. **JSON in Redis, never pickles.** What is in Redis cannot run anything when read, and an entry that can't be parsed
   (an older format after an upgrade) is treated as absent and replaced.
7. **Never on the investigation's path.** The anomaly detector and the agent's tools read live data; only the GraphQL
   resolvers read the cache, and only the consumer's write path invalidates it. If `REDIS_CONTROL_HOST` is unset there
   is no cache at all (the default for the laptop and Compose).
8. **Metrics** `cache_requests_total{cache,result="hit|miss"}` and `cache_errors_total{cache,operation}` on the agent's
   `/metrics`, the same names the shop's product cache uses (so Grafana's cache dashboard can show both, split by `job`:
   step 12.3b).

## Consequences
- A visitor can see an incident list up to a few milliseconds older than the database (between the consumer's write and
  its `INCR`), never older than the last invalidation. If Redis was away during an invalidation: bypass, up to 300 s.
- The first query after a write pays the full price again (a stampede on a cold key is not prevented: with a handful of
  visitors it isn't a problem, and a lock would be one more thing to fail).
- Proven here: the logic against a fake Redis (26 tests; 23 deliberate bugs, each caught by a test), the real client
  against a closed port (3 tests: fail-open, quick). Written but run only in CI (`ci-python` gets a Redis service
  container, and fails if one is skipped): 2 tests on a real server (green on #124).

## Addendum 1 (12.3b): the cluster half
- **`redis-control` is the shop's Redis chart a second time** (`deploy/helm/redis`, values `values-control.yaml`): release
  `redis-control` in `opspilot-agent`, 64 MB, least-recently-used eviction, no disk. **Its own password**
  (`REDIS_CONTROL_PASSWORD` in `.env`, the Secret `redis-control` in `opspilot-agent` made by `secrets-from-env.sh`): the
  data plane's `REDIS_PASSWORD` can't open it. Installed by `agent-up.sh` before the agent, with `helm test`.
- **Network:** only pods labelled `app.kubernetes.io/name=agent` may connect (the chart's `allowedApps`); the agent's own
  policy gained one egress rule to that pod and port. `opspilot-agent` stays default-deny for everything else.
  `network-policy-check.sh` refuses intruders in three namespaces and the gateway's and inventory's pods.
- **The agent chart:** `controlCache.host` (default `redis-control`; empty = no cache) becomes `REDIS_CONTROL_HOST/PORT/
  PASSWORD`. The tool servers still get only their own variables, so the password never reaches them.
- **Grafana:** the cache dashboard's panels are split by `job` (`inventory-service` and `agent`), so the two caches are
  never added together.
- **Proven in a cluster by `agent-check.sh` step 6** (the `k8s` workflow): two identical list queries and the second is a
  hit; a new incident is in the list within 1 s of its row being written although the page before it was cached; with
  `redis-control` scaled to 0 the answers are the same, errors are counted, and Redis is read again once it is back; the
  mean of 20 answers with and without Redis is printed. The first run's numbers go in `docs/PROGRESS.md` from that log.
