import type { ShopMode } from './shared/types'

// Which of the two shops this is, and every text that differs between them. The build puts the word in here, so only one
// side of each choice below ends up in the files.
export const MODE: ShopMode = import.meta.env.VITE_DESKBASKET_MODE

interface ModeText {
  label: string
  line: string // on every page: a visitor always knows that nothing here is a real purchase
  payWith: string
  place: string // the button
  placing: string // the button, while the order is on its way
  confirmed: string
  orderNotFound: string
  noOrders: string
  forget: string // the button that clears "My orders"…
  forgetAsk: string // …and what it asks first
}

const demo: ModeText = {
  label: 'Demo mode',
  line: 'Demo only. DeskBasket is a pretend shop. Orders are pretend and stay in your browser.',
  payWith: 'Demo Pay (pretend, no money moves)',
  place: 'Place pretend order',
  placing: 'Placing your pretend order…',
  confirmed: 'Your pretend order is confirmed.',
  orderNotFound: "We can't find that order on this device.",
  noOrders: 'No orders yet. Pretend orders you place will show up here.',
  forget: 'Reset demo data',
  forgetAsk: 'Clear all pretend orders and carts on this device?',
}

const live: ModeText = {
  label: 'Live mode',
  line: 'Test shop. Orders go to a real test backend. No real money moves and nothing is delivered.',
  payWith: 'Payment is handled by the test backend. No money moves.',
  place: 'Place order',
  placing: 'Placing your order…',
  confirmed: 'Your order is confirmed.',
  orderNotFound: 'The shop has no order with that number.',
  noOrders: 'No orders yet. Orders you place from this browser will show up here.',
  forget: 'Forget my orders on this device',
  forgetAsk: "Forget the orders listed here on this device? They stay in the shop's records.",
}

export const TEXT: ModeText = import.meta.env.VITE_DESKBASKET_MODE === 'live' ? live : demo
