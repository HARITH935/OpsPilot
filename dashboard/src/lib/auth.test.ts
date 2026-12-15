import { describe, expect, it, vi } from 'vitest'
import type { Me, Viewer } from '../types/auth'
import {
  capabilities,
  displayName,
  fetchMe,
  highestRole,
  loginFailed,
  loginUrl,
  logout,
  parseMe,
  xsrfToken,
} from './auth'

const answer = (status: number, body?: unknown): typeof fetch =>
  vi.fn(() => Promise.resolve(new Response(body === undefined ? null : JSON.stringify(body), { status })))

const me = (subject: string, roles: Me['roles']): Me => ({ subject, roles, expiresAt: '2026-12-15T12:30:00Z' })

describe('parseMe', () => {
  it('accepts what the gateway sends', () => {
    expect(parseMe({ subject: 'github:octocat', roles: ['VIEWER'], expiresAt: '2026-12-15T12:30:00Z' })).toEqual(
      me('github:octocat', ['VIEWER']),
    )
  })

  it.each([
    ['not an object', 'hello'],
    ['null', null],
    ['no subject', { roles: ['VIEWER'], expiresAt: 'x' }],
    ['an unknown role', { subject: 'a', roles: ['ROOT'], expiresAt: 'x' }],
    ['roles that are not a list', { subject: 'a', roles: 'ADMIN', expiresAt: 'x' }],
    ['no expiry', { subject: 'a', roles: [] }],
  ])('rejects %s', (_name, data) => {
    expect(() => parseMe(data)).toThrow('/auth/me')
  })
})

describe('fetchMe', () => {
  it('returns who is logged in', async () => {
    const fetchFn = answer(200, { subject: 'github:octocat', roles: ['ADMIN'], expiresAt: '2026-12-15T12:30:00Z' })
    expect(await fetchMe(fetchFn)).toEqual(me('github:octocat', ['ADMIN']))
    expect(fetchFn).toHaveBeenCalledWith('/auth/me', expect.anything())
  })

  it('returns null on 401: a visitor who is not logged in is normal, not an error', async () => {
    expect(await fetchMe(answer(401))).toBeNull()
  })

  it('throws when the gateway is broken, so the page does not say "log in"', async () => {
    await expect(fetchMe(answer(502))).rejects.toThrow('502')
  })
})

describe('xsrfToken', () => {
  it('finds the token among other cookies', () => {
    expect(xsrfToken('a=1; XSRF-TOKEN=abc-123; b=2')).toBe('abc-123')
  })
  it('keeps "=" inside the value and decodes it', () => {
    expect(xsrfToken('XSRF-TOKEN=a%3Db')).toBe('a=b')
  })
  it('is null without the cookie (HttpOnly cookies never show up here, which is the point)', () => {
    expect(xsrfToken('opspilot_token=x; other=1')).toBeNull()
    expect(xsrfToken('')).toBeNull()
  })
})

describe('logout', () => {
  it('POSTs with the CSRF header the gateway demands', async () => {
    const fetchFn = answer(204)
    await logout('XSRF-TOKEN=tok', fetchFn)
    expect(fetchFn).toHaveBeenCalledWith('/auth/logout', { method: 'POST', headers: { 'X-XSRF-TOKEN': 'tok' } })
  })

  it('fails loudly when the gateway refuses (for example 403 without the token)', async () => {
    await expect(logout('', answer(403))).rejects.toThrow('403')
  })
})

describe('login helpers', () => {
  it('builds the gateway login address', () => {
    expect(loginUrl('http://localhost:8080')).toBe('http://localhost:8080/oauth2/authorization/github')
    expect(loginUrl('')).toBe('/oauth2/authorization/github') // same origin in production
  })
  it('spots the gateway\'s failed-login redirect', () => {
    expect(loginFailed('?login=failed')).toBe(true)
    expect(loginFailed('')).toBe(false)
    expect(loginFailed('?login=ok')).toBe(false)
  })
})

describe('names and roles', () => {
  it('shows the GitHub name without the prefix', () => {
    expect(displayName(me('github:octocat', ['VIEWER']))).toBe('octocat')
    expect(displayName(me('admin', ['ADMIN']))).toBe('admin') // a local demo user
  })
  it('picks the highest role', () => {
    expect(highestRole(me('a', ['VIEWER', 'ADMIN']))).toBe('ADMIN')
    expect(highestRole(me('a', ['ENGINEER']))).toBe('ENGINEER')
    expect(highestRole(me('a', []))).toBe('VIEWER')
  })
})

describe('capabilities: who sees which buttons', () => {
  const user = (roles: Me['roles']): Viewer => ({ status: 'user', me: me('a', roles) })

  it('anonymous visitors can only read', () => {
    expect(capabilities({ status: 'anonymous' })).toEqual({ read: true, breakIt: false, approve: false })
  })
  it('nobody gets write buttons while we do not know who they are, or after an error', () => {
    expect(capabilities({ status: 'loading' }).approve).toBe(false)
    expect(capabilities({ status: 'error', message: 'x' }).breakIt).toBe(false)
  })
  it('a VIEWER (any GitHub user not on the allowlist) can break things but not approve', () => {
    expect(capabilities(user(['VIEWER']))).toEqual({ read: true, breakIt: true, approve: false })
  })
  it('an ENGINEER cannot approve either: only ADMIN', () => {
    expect(capabilities(user(['ENGINEER'])).approve).toBe(false)
  })
  it('an ADMIN can approve', () => {
    expect(capabilities(user(['ADMIN'])).approve).toBe(true)
  })
})
