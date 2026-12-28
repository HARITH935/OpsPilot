import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { openBridge } from '../data/bridge'
import { openCatalogue } from '../data/catalogue'
import { openOrders } from '../data/following'
import { openStorage } from '../data/storage'
import '../styles.css'
import { App } from './App'

const root = document.getElementById('root')
if (!root) throw new Error('shop/index.html has no #root element')

openStorage()
openBridge()
openCatalogue()
openOrders()
createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
