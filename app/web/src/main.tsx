import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// Only the Sinhala and Tamil script subsets; Latin text keeps Inter.
import '@fontsource/noto-sans-sinhala/sinhala-400.css'
import '@fontsource/noto-sans-sinhala/sinhala-600.css'
import '@fontsource/noto-sans-tamil/tamil-400.css'
import '@fontsource/noto-sans-tamil/tamil-600.css'
import './index.css'
import './styles/components.css'
import './theme/theme'
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
