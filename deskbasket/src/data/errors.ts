import type { ApiError, ApiErrorKind } from '../shared/types'

// What went wrong when the shop asked for data, in the words of the contract
export class ShopError extends Error implements ApiError {
  readonly kind: ApiErrorKind
  readonly httpStatus: number | null
  readonly code: string
  readonly retryAfterSeconds: number | null

  constructor(kind: ApiErrorKind, details: { httpStatus?: number; code?: string; message?: string; retryAfterSeconds?: number | null } = {}) {
    super(details.message ?? kind)
    this.kind = kind
    this.httpStatus = details.httpStatus ?? null
    this.code = details.code ?? kind.toUpperCase().replace('-', '_')
    this.retryAfterSeconds = details.retryAfterSeconds ?? null
  }
}
