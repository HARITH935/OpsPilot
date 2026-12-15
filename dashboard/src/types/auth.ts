// What GET /auth/me answers (gateway: MeResponse.java). Hand-written, as the plan says (Part A section 7).
export type Role = 'VIEWER' | 'ENGINEER' | 'ADMIN'

export interface Me {
  subject: string // "github:octocat", or a demo user's name locally
  roles: Role[]
  expiresAt: string // ISO time; the gateway's JWT lives 30 minutes
}

// Who is looking at the page. `anonymous` can read everything but change nothing.
export type Viewer =
  | { status: 'loading' }
  | { status: 'anonymous' }
  | { status: 'user'; me: Me }
  | { status: 'error'; message: string } // the gateway didn't answer: not the same as "not logged in"
