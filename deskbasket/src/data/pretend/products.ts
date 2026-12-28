// The ten products of the real backend (services/inventory-service, V2__seed_products.sql) with their first stock. A test
// compares the two lists. Only the demo build contains this file.
export const PRODUCTS = [
  { sku: 'SKU-1', name: 'Mechanical Keyboard', price: 89.99, stock: 500 },
  { sku: 'SKU-2', name: 'Wireless Mouse', price: 29.99, stock: 800 },
  { sku: 'SKU-3', name: 'USB-C Hub', price: 39.5, stock: 400 },
  { sku: 'SKU-4', name: '4K Monitor 27-inch', price: 329, stock: 150 },
  { sku: 'SKU-5', name: 'Noise-Cancelling Headphones', price: 199, stock: 250 },
  { sku: 'SKU-6', name: 'HD Webcam', price: 59.9, stock: 300 },
  { sku: 'SKU-7', name: 'Laptop Stand', price: 34.95, stock: 600 },
  { sku: 'SKU-8', name: 'Portable SSD 1 TB', price: 119, stock: 350 },
  { sku: 'SKU-9', name: 'Ergonomic Office Chair', price: 249, stock: 100 },
  { sku: 'SKU-10', name: 'Limited Edition Desk Mat', price: 24.99, stock: 3 }, // so few on purpose: it sells out in a demo
]
