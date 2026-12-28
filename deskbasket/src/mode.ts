import type { ShopMode } from './shared/types'

// Which of the two shops this is, and every text that differs between them. The build puts the word in here, so only one
// side of each choice below ends up in the files.
export const MODE: ShopMode = import.meta.env.VITE_DESKBASKET_MODE

interface ModeText {
  label: string
  line: string // on every page: a visitor always knows that nothing here is a real purchase
  orderNotFound: string
  noOrders: string
}

const demo: ModeText = {
  label: 'Demo mode',
  line: 'Demo only. DeskBasket is a pretend shop. Orders are pretend and stay in your browser.',
  orderNotFound: "We can't find that order on this device.",
  noOrders: 'No orders yet. Pretend orders you place will show up here.',
}

const live: ModeText = {
  label: 'Live mode',
  line: 'Test shop. Orders go to a real test backend. No real money moves and nothing is delivered.',
  orderNotFound: 'The shop has no order with that number.',
  noOrders: 'No orders yet. Orders you place from this browser will show up here.',
}

export const TEXT: ModeText = import.meta.env.VITE_DESKBASKET_MODE === 'live' ? live : demo
