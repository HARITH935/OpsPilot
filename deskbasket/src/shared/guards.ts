import type { Order, OrderItem, Product } from './types'

// Is something from outside (the network, the browser's storage, another tab) what it should be? TypeScript can't know:
// it is gone by the time the page runs.
export const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)

export const isProduct = (value: unknown): value is Product =>
  isRecord(value) &&
  typeof value.sku === 'string' &&
  typeof value.name === 'string' &&
  [value.price, value.stock, value.reserved, value.available].every((number) => typeof number === 'number')

export const isItem = (value: unknown): value is OrderItem => isRecord(value) && typeof value.sku === 'string' && Number.isInteger(value.qty) && Number(value.qty) > 0

export const isOrder = (value: unknown): value is Order =>
  isRecord(value) &&
  typeof value.id === 'string' &&
  ['PENDING', 'CONFIRMED', 'CANCELLED'].includes(value.status as string) &&
  (value.totalAmount === null || typeof value.totalAmount === 'number') &&
  Array.isArray(value.items) &&
  value.items.every(isItem) &&
  isTime(value.createdAt) &&
  isTime(value.updatedAt)

export const isTime = (value: unknown): value is string => typeof value === 'string' && !Number.isNaN(Date.parse(value))
