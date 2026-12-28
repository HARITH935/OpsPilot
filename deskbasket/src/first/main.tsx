import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../styles.css'
import { FirstPage } from './FirstPage'

const root = document.getElementById('root')
if (!root) throw new Error('index.html has no #root element')

createRoot(root).render(
  <StrictMode>
    <FirstPage />
  </StrictMode>,
)
