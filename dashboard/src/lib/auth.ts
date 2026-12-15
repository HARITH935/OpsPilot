import type { Me, Role, Viewer } from '../types/auth'

const ROLES: readonly Role[] = ['VIEWER', 'ENGINEER', 'ADMIN']
const isRole = (value: unknown): value is Role => ROLES.some((role) => role === value)

// Checks the shape of what the gateway sent instead of trusting it (TypeScript types vanish at runtime).
export function parseMe(data: unknown): Me {
  if (typeof data !== 'object' || data === null) throw new Error('/auth/me: not an object')
  const { subject, roles, expiresAt } = data as Record<string, unknown>
  if (typeof subject !== 'string' || subject === '') throw new Error('/auth/me: no subject')
  if (!Array.isArray(roles) || !roles.every(isRole)) throw new Error('/auth/me: unknown roles')
  if (typeof expiresAt !== 'string') throw new Error('/auth/me: no expiresAt')
  return { subject, roles, expiresAt }
}

// Who is logged in? 401 means "nobody" (null) - a normal answer for a visitor. Anything else that isn't 200 is a real
// problem (gateway down, 5xx) and throws, so the page can say "can't reach the gateway" instead of "log in".
export async function fetchMe(fetchFn: typeof fetch = fetch): Promise<Me | null> {
  const response = await fetchFn('/auth/me', { headers: { Accept: 'application/json' } })
  if (response.status === 401) return null
  if (!response.ok) throw new Error(`/auth/me answered ${String(response.status)}`)
  return parseMe(await response.json())
}

// The gateway sets a readable XSRF-TOKEN cookie on every response; a write must send it back as X-XSRF-TOKEN
// ("double-submit cookie", ADR 0022). Another site can't read our cookie, so it can't forge the header.
export function xsrfToken(cookieHeader: string): string | null {
  for (const part of cookieHeader.split(';')) {
    const [name, ...value] = part.trim().split('=')
    if (name === 'XSRF-TOKEN') return decodeURIComponent(value.join('='))
  }
  return null
}

export async function logout(cookieHeader: string, fetchFn: typeof fetch = fetch): Promise<void> {
  const headers: Record<string, string> = {}
  const token = xsrfToken(cookieHeader)
  if (token) headers['X-XSRF-TOKEN'] = token
  const response = await fetchFn('/auth/logout', { method: 'POST', headers })
  if (!response.ok) throw new Error(`/auth/logout answered ${String(response.status)}`)
}

// Login is a normal page navigation to the gateway (the OAuth flow redirects through github.com), not a fetch.
export const loginUrl = (gatewayUrl: string): string => `${gatewayUrl}/oauth2/authorization/github`

// After a failed login the gateway comes back with ?login=failed (GithubLoginHandler)
export const loginFailed = (search: string): boolean => new URLSearchParams(search).get('login') === 'failed'

// "github:octocat" -> "octocat"
export const displayName = (me: Me): string => me.subject.replace(/^github:/, '')

// The highest role wins: ADMIN > ENGINEER > VIEWER
export function highestRole(me: Me): Role {
  return [...ROLES].reverse().find((role) => me.roles.includes(role)) ?? 'VIEWER'
}

// What the UI offers. This only decides which buttons to show; the gateway and agent check the real permission
// on every request (a hidden button is not security).
export interface Capabilities {
  read: boolean // everything on the dashboard, also for anonymous visitors
  breakIt: boolean // "Break it yourself": any logged-in user (rate-limited server-side)
  approve: boolean // Approve / Reject a remediation: ADMIN only
}

export function capabilities(viewer: Viewer): Capabilities {
  if (viewer.status !== 'user') return { read: true, breakIt: false, approve: false }
  return { read: true, breakIt: true, approve: viewer.me.roles.includes('ADMIN') }
}
