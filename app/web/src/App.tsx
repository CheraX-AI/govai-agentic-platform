import { lazy, Suspense, useEffect } from 'react'
import UnavailablePage from './pages/UnavailablePage'
import { AuthProvider } from './auth/AuthProvider'
import AppRouter from './routing/AppRouter'

// Vite eliminates this import and its synthetic service from production builds.

const ChatPreview = import.meta.env.DEV ? lazy(() => import('./dev/ChatPreview')) : null
const TemplateGallery = import.meta.env.DEV ? lazy(() => import('./components/chatTemplates/gallery/TemplateGallery')) : null

const NotificationsPreview = import.meta.env.DEV
  ? lazy(() => import('./dev/NotificationsPreview')) : null

export default function App() {
  const developerChat = import.meta.env.DEV && new URLSearchParams(location.search).get('tools') === '1'
  useEffect(() => {
    if (import.meta.env.DEV && location.pathname === '/preview/chat' && !developerChat) location.replace('/app/chat')
  }, [developerChat])

  // Bypass session mounting only for the explicitly isolated development preview.

  if (location.pathname === '/preview/templates') {
    return TemplateGallery ? <Suspense fallback={<p role="status">Loading template gallery...</p>}><TemplateGallery /></Suspense> : <UnavailablePage />
  }
  if (location.pathname === '/preview/chat') {
    if (import.meta.env.DEV && !developerChat) return null
    return ChatPreview ? (
      <Suspense fallback={<p role="status">Loading chat preview...</p>}>
        <ChatPreview />
      </Suspense>
    ) : <UnavailablePage />
  }
  if (location.pathname === '/preview/notifications') {
    return NotificationsPreview ? (
      <Suspense fallback={<p role="status">Loading notification preview…</p>}>
        <NotificationsPreview />
      </Suspense>
    ) : <UnavailablePage />
  }
  return <AuthProvider><AppRouter /></AuthProvider>
}
