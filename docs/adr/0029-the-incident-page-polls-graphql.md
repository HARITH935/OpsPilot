# ADR 0029 — The incident page polls GraphQL instead of a WebSocket

- **Status:** Accepted (Harith, 2026-12-17: "ok" to polling for the live view)
- **Date:** 2026-12-17
- **Changes:** Part B §B11 ("Realtime via WebSocket `/ws/incidents`") for the incident detail page, step 12.6c

## Context
B11 plans a WebSocket from the agent to the dashboard so an incident updates live. Every request to the agent goes
through the gateway (ADR 0026: one front door for login, rate limiting and the circuit breaker). The gateway is Spring
Cloud Gateway Server MVC 5.0.4, whose jar has no WebSocket proxy classes: a `/ws/incidents` route would need custom Java
(a handshake interceptor and a bidirectional relay), or a second route from Traefik straight to the agent, which skips
the gateway's rate limit and auth.

## Decision
The incident page asks `incident(id)` through the gateway's `/graphql` every 5 s while it is open. Since 12.6a the agent
writes the incident's row and tells its cache after **every graph step**, so each ask sees the newest step, and the cache
(12.3) makes the repeat asks cheap. A failed refresh keeps the last data on screen (its time is shown); the list polls
the same way every 10 s.

## Consequences
- A new step shows up within 5 s, not instantly: fine for an investigation that takes minutes.
- No new Java, no route that bypasses the gateway's protections; the anonymous read path stays one `POST /graphql`.
- Cost: one small cached read per open page per 5 s, inside the gateway's rate limit.
- **Revisit** if a step needs sub-second updates, or the Approve/Reject flow wants pushed prompts (Phase 10): then add a
  WebSocket proxy in the gateway (custom Java, its own ADR). `watchSource` (`dashboard/src/lib/useSource.ts`) is the one
  place that would change.
