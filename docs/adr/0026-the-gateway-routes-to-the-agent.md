# ADR 0026 — The gateway routes the incident history to the agent

- **Status:** Accepted (Harith, 2026-12-16: "go", on the plan in ADR 0025 to do the gateway route as 12.2b)
- **Date:** 2026-12-16
- **Changes:** Part B §B2.4 (the gateway routes `/graphql` and `/api/incidents/**` to the agent), §B5.6, §B8 (a rule
  across two namespaces)

## Context
ADR 0025 built `/graphql` in the agent, reachable only inside the cluster. Part B wants one front door for auth and
rate limiting: the Command Center talks to the gateway, the gateway talks to the agent. The agent lives in its own
namespace (`opspilot-agent`), both namespaces are closed by default (NetworkPolicies), and the gateway's CSRF rule
(ADR 0022) locks every cookie-authenticated write.

## Decision
1. **Two routes** in `application.yml`, to `AGENT_SERVICE_URL` (default `http://localhost:9000`; in the chart
   `http://agent.opspilot-agent.svc:9000`): `incidents` = `Path=/api/incidents/**`, `graphql` = `Path=/graphql`. Both
   under the gateway's own `Resilience` filter (timeout, circuit breaker, retries), timeouts 3 s and 5 s (a query may
   read several checkpoints and ask Prometheus and Jaeger).
2. **Rate limits:** `/graphql` has its own budget name (`graphql`), `/api/incidents` too (`incidents`): a Command Center
   that refreshes can't use up the shop's budget, and the metric `gateway_ratelimit_rejected_total{route=...}` tells them
   apart. Same per-user (20/s) and per-IP (10/s) numbers as the other routes, and the same fail-open when Redis is away.
3. **CSRF: `/graphql` is exempt from the cookie's CSRF lock.** Its only POSTs are queries (the schema has no mutation,
   ADR 0025), so a forged one changes nothing, and another site's page cannot read the answer (no CORS). Every other
   write with the cookie still needs the token (a test pins both). **If a mutation is ever added to the agent's
   schema, this exemption must go first.**
4. **Front door:** `/graphql` joins `/api`, `/auth` and `/.well-known` as a path Traefik routes to the gateway;
   `/api/incidents` was already covered by `/api`.
5. **Network rules across two namespaces, each side opens only its half:** the shop chart's gateway policy gets an
   egress rule to the agent pods (namespace `opspilot-agent`, port 9000); the agent chart's policy gets an ingress rule
   from the gateway pods (namespace `opspilot-apps`). Nothing else in the shop reaches the agent.
6. **The REST answer `GET /api/incidents/{id}` no longer includes each evidence item's `detail`** (the tools' raw
   output): the route makes that endpoint public, and GraphQL already leaves it out (ADR 0025, decision 5).
7. **No identity is passed to the agent yet.** The gateway forwards the request as it is (cookie and Authorization
   included), and the agent verifies nothing: today it only serves public reads. Approve/Reject (Phase 10 / 12.6) will
   need the agent to check the gateway's JWT against its JWKS (or the gateway to add a trusted header) — decided there.

## Consequences
- A shop installed without the agent answers `/graphql` with 503 (connection refused → the route's breaker), not 404.
- The gateway pod needs `AGENT_SERVICE_URL`; a Compose stack has no agent, so the default points nowhere.
- The Java side is proven by `GatewayRoutingTest` and `GithubLoginIntegrationTest` (a mutation check on the CSRF
  exemption). **The cluster cannot prove the route in this PR:** the `k8s` workflow deploys the images published from
  `main` (the tag in `values.yaml`), so a PR's gateway code is not in that cluster. The check through Traefik (POST
  /graphql lists an incident, the REST answer has no `detail`, GET /graphql is refused) comes in the PR that bumps the
  image tag after this one is merged: first attempt in this PR failed for exactly that reason (the old gateway
  answered 404). That PR (tag `sha-8486d9c`, the merge of #119) restores the check as `agent-check.sh` step 5.
