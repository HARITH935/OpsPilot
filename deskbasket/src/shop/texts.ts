import type { ApiError, CancelReason } from '../shared/types'

// What the customer reads when an order doesn't go the usual way. Each says what happened to the order, and what to do
interface Words {
  title: string
  body: string
}

const SAFE = 'Trying again is safe.'
const ONE_ORDER = `${SAFE} It will never create two orders.`

export const NOT_REACHED: Words = {
  title: "We can't reach the shop service.",
  body: `The shop isn't answering. Nothing was changed except your cart. Try again in a moment. ${SAFE}`,
}
export const ORDERING_TROUBLE = 'Ordering is having trouble right now. If an order fails, you can try again.'
export const UNSURE = `We're not sure your last order went through. ${SAFE}`

// The order couldn't be placed: the shop never took it
export function whyNotPlaced({ kind, httpStatus, code }: ApiError): Words {
  switch (kind) {
    case 'rejected':
      return { title: "Some items can't be ordered.", body: 'Check the quantities in your cart.' }
    case 'rate-limited':
      return { title: 'Too many requests.', body: `Please wait a moment. ${SAFE}` }
    case 'network':
      return code === 'OFFLINE' ? { title: 'You seem to be offline.', body: `Check your connection, then try again. ${SAFE}` } : NOT_REACHED
    case 'not-found':
      return NOT_REACHED
    default:
      return httpStatus === 503
        ? { title: 'The shop is having a problem.', body: `The shop can't take orders right now. ${ONE_ORDER}` }
        : { title: "We couldn't place your order.", body: `Something went wrong on our side. ${ONE_ORDER}` }
  }
}

// The shop took the order, and then had to give it up
export const WHY_CANCELLED: Record<CancelReason, string> = {
  OUT_OF_STOCK: 'Sorry, some items ran out of stock. No payment was taken.',
  UNKNOWN_PRODUCT: 'One of the items is no longer sold here. No payment was taken.',
  PAYMENT_FAILED: "The payment didn't go through, so the order was cancelled. Your items were released.",
  TIMEOUT: 'It took too long to confirm, so the order was cancelled. Your items were released.',
}

export const PENDING: Words = { title: "We're working on your order.", body: "You can leave this page. We'll keep going." }
export const SLOW: Words = { title: 'Still working on your order.', body: 'This is taking longer than usual. Your order is not lost. It may still be confirmed.' }
export const LOST_TOUCH: Words = { title: "We couldn't check your order just now.", body: 'The order may have gone through. Check again, or look in My orders.' }

// The start of an order's long number: enough to tell a customer's own orders apart
export const shortNumber = (id: string): string => `#${id.replace(/[^a-z0-9]/gi, '').slice(0, 4).toUpperCase()}`
