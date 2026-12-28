import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { openBridge } from '../data/bridge'
import { openStorage } from '../data/storage'
import '../styles.css'
import { FirstPage } from './FirstPage'

const root = document.getElementById('root')
if (!root) throw new Error('index.html has no #root element')

if (window.location.hash.startsWith('#/')) {
  // OpsPilot lived at this address before the shop came. Its old links (/#/incidents/…) still lead to it
  window.location.replace(`opspilot/${window.location.hash}`)
} else {
  openStorage()
  openBridge()
  createRoot(root).render(
    <StrictMode>
      <FirstPage />
    </StrictMode>,
  )
}
