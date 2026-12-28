import type { Route } from '../lib/router'

// The backend knows no categories, so the shop sorts its ten products itself
export const CATEGORIES = [
  { id: 'typing-and-pointing', name: 'Typing and Pointing', skus: ['SKU-1', 'SKU-2'] },
  { id: 'display-and-audio', name: 'Display and Audio', skus: ['SKU-4', 'SKU-5', 'SKU-6'] },
  { id: 'storage-and-hubs', name: 'Storage and Hubs', skus: ['SKU-3', 'SKU-8'] },
  { id: 'workspace', name: 'Workspace', skus: ['SKU-7', 'SKU-9', 'SKU-10'] },
]

// Home without a category, or with one that doesn't exist, shows everything
export const categoryOf = (route: Route) => (route.page === 'home' ? CATEGORIES.find(({ id }) => id === route.category) : undefined)
