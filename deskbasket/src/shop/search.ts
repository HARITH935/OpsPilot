import type { Product } from '../shared/types'

// Every word the visitor typed has to be somewhere in the name, in any order: "hub usb" finds the USB-C Hub
export function search(products: Product[], query: string): Product[] {
  const words = query.toLowerCase().split(/\s+/).filter((word) => word !== '')
  return products.filter(({ name }) => words.every((word) => name.toLowerCase().includes(word)))
}
