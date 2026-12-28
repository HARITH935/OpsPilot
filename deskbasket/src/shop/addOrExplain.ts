import { toast } from 'sonner'
import { addToCart } from '../data/cart'
import { REFUSALS, type Refusal } from '../shared/cart'
import type { Product } from '../shared/types'

export function explain(refusal: Refusal): void {
  toast(REFUSALS[refusal], { id: refusal }) // the id: pressing + five times shows one message, not five
}

// Puts a product in the cart, or tells the visitor why it can't be done. True if it went in
export function addOrExplain(product: Product, qty = 1): boolean {
  const refusal = addToCart(product, qty)
  if (refusal !== null) explain(refusal)
  return refusal === null
}
