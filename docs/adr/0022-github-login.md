# ADR 0022 — Log in with GitHub: a stateless gateway, a token cookie, CSRF tokens

- **Status:** Accepted (Harith, 2026-12-13: "start 12.1 in parallel")
- **Date:** 2026-12-13

## Context
Part B §B2.4 and Phase 12.1 ask for a GitHub OAuth2 login in the gateway: the authorization-code flow through Spring
Security's OAuth2 Client, the gateway's own JWT (`sub = github:<login>`) in an `HttpOnly; Secure; SameSite=Lax` cookie,
ADMIN for the logins in `ADMIN_GITHUB_LOGINS` and VIEWER for everyone else, the client secret as a Sealed Secret.

Four things B2.4 leaves open:
1. **Where the login is remembered between the two requests.** The flow is two requests: the gateway sends the browser
   to GitHub with a random `state`, and GitHub sends it back with a one-time code and that state. Spring keeps the
   outgoing request in an HTTP session by default. The gateway has no sessions (`STATELESS` since 2.8), and a second
   gateway pod wouldn't know the first pod's sessions.
2. **CSRF.** A token in the `Authorization` header can't be forged by another site; a cookie is added by the browser
   by itself. `SecurityConfig` said this would be looked at again when the token moved into a cookie.
3. **Whether login is optional.** It needs an OAuth App on GitHub: a local run, the e2e tests, and the CI cluster don't
   have one.
4. **GitHub's own access token.** Spring keeps it by default, in memory, so the app can call GitHub for the user later.

Harith also decided (2026-12-13) to build 12.1 **while Phase 8 is still open**: an exception to "work strictly in
order", for this step only, because the work kept waiting on training and data collection.

## Decision
1. **The login is remembered in a signed cookie, not a session.** `LoginStateCookie` stores Spring's outgoing request
   (state, redirect URI, PKCE secret…) as a small JWT signed with the gateway's own RSA key: `HttpOnly; Secure;
   SameSite=Lax`, 5 minutes, `Path=/login/oauth2/code/`, deleted when used. On the way back it must have our
   signature, not be expired, and hold the state GitHub returned; otherwise the login fails.
   - It carries a **different issuer** (`opspilot-gateway/github-login`), so a login cookie is never accepted as an
     access token and the other way round. A mutation test proved it matters: with one issuer, the login cookie
     opened `/auth/me` (200).
   - **PKCE** (`requireProofKey`): GitHub gets only the hash of a secret the gateway keeps, so a stolen code is useless.
2. **The token cookie is read after the header.** `TokenCookie` is Spring's token reader: the `Authorization` header
   first (demo users, Locust, evals, the agent), then the `opspilot_token` cookie. One kind of JWT, one set of checks.
   A dead cookie (expired, or signed by a temporary key before a restart) answers 401 once and is deleted with it, so
   the visitor isn't locked out of the shop until it expires.
3. **Writes that rely on the cookie need a CSRF token** ("double-submit cookie", Spring Security's `csrf().spa()`):
   every response carries `XSRF-TOKEN`, a cookie our own page can read and another site can't, and the page sends it
   back as `X-XSRF-TOKEN`. Exempt: safe methods (GET, HEAD, OPTIONS, TRACE) and requests whose token is in the header.
   - The rule is set on the finished `CsrfFilter` (`withObjectPostProcessor`). The resource-server configuration tells
     the CSRF filter to skip *every* request its token reader finds a token in, and since the reader also reads the
     cookie, that skip would have switched CSRF off exactly for the cookie. A test caught it (a write with only the
     cookie got 201); the post-processor puts back the precise rule.
4. **Off unless `GITHUB_LOGIN_ENABLED=true`**, like the demo users; switched on without `GITHUB_CLIENT_ID` and
   `GITHUB_CLIENT_SECRET`, the gateway refuses to start. Compose passes the settings from `.env`; the Helm chart doesn't
   set them yet, so the CI cluster runs without it.
5. **GitHub's token is dropped** right after the login (`ForgetGithubTokens`): the gateway has issued its own JWT and
   never calls GitHub for the user again.
6. **`/auth/me` and `/auth/logout`**: the page can't read its own `HttpOnly` cookie, so it asks who is logged in;
   logout deletes the cookie. Both count against the normal rate-limit budgets (route `auth`), not the login's 10 a
   minute.

## Consequences
- The gateway still keeps no sessions and works with more than one pod (they share the signing key, Secret
  `gateway-jwt`).
- **Logout can't revoke a token:** it deletes the cookie, but a copied JWT stays valid until it expires (30 min). The
  price of stateless tokens; a deny-list in Redis would be the fix if it ever matters.
- **Known gap:** the two GitHub-login endpoints aren't rate-limited. Spring Security answers them itself, and the rate
  limiter runs after Spring Security. A callback only reaches GitHub with a genuine, unexpired login cookie, and
  GitHub limits our app on its side.
- Every response now carries a `Set-Cookie: XSRF-TOKEN` while the client has none: harmless for API clients.
- `Secure` cookies work on `http://localhost` in Chrome and Firefox (they treat localhost as secure).
- **Still open, with Phase 5.2:** the client secret as a Sealed Secret, and the settings in the Helm chart.
- **Verified:** 12 integration tests run the whole flow through the real gateway against two fake GitHub servers
  (state, PKCE, the cookie's flags, ADMIN / VIEWER, CSRF, a forged return, logout), plus unit tests and two mutations.
  The live check against github.com itself needs Harith's OAuth App.

## Alternatives considered
- **Spring's session for the login state** (no code): rejected. It would bring back server-side sessions and fail
  whenever GitHub's return lands on another gateway pod.
- **The login state in Redis:** rejected. A new dependency for the login, and Redis may be the thing that's down (C09).
- **Java serialization of the request into a cookie** (a common tutorial approach): rejected. Deserializing what a
  browser sends back is a classic remote-code-execution hole; a signed JWT of plain strings is not.
- **SameSite=Lax alone against CSRF:** rejected as the only lock. It depends on the browser, and "same site" includes
  other ports on localhost. The CSRF token costs one header in the Command Center.
