import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { openCatalogue } from '../data/catalogue'
import { openStorage } from '../data/storage'
import '../styles.css'
import { App } from './App'

const root = document.getElementById('root')
if (!root) throw new Error('shop/index.html has no #root element')

openStorage()
openCatalogue()
createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
