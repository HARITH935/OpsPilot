import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import './index.css'
import { openShopChannel } from './lib/shopStore'

const root = document.getElementById('root')
if (!root) throw new Error('index.html has no #root element')

// Beside the shop only (WITH_SHOP in config.ts). Written out here: only so does Vite leave the look and its font out of every
// other build
if (import.meta.env.VITE_WITH_SHOP === 'true') {
  await import('./beside-the-shop.css')
  openShopChannel()
}

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
