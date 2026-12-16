import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import AccessGate from './components/shell/AccessGate'
import { ConfirmProvider } from './components/shared/ConfirmDialog'
import './styles.css'
import './workspace.css'
import './workbench.css'
import './moon-theme.css'
import './components/team/chat-workspace.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AccessGate><ConfirmProvider><App /></ConfirmProvider></AccessGate>
  </StrictMode>,
)
