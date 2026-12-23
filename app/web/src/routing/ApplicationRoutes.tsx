import { useEffect, useLayoutEffect, useRef } from 'react'
import { AssistantRuntimeProvider } from '@assistant-ui/react'
import { useAuth } from '../auth/AuthContext'
import { ProtectedRoute } from '../auth/ProtectedRoute'
import { useGovRuntime } from '../chat/assistant/runtime'
import { useConversation } from '../chat/useConversation'
import { useConversationList } from '../chat/useConversationList'
import { ApplicationPageLayout } from '../components/layout/ApplicationPageLayout'
import type { RecentChats } from '../components/layout/SidebarRecent'
import { NotificationProvider } from '../notifications/NotificationProvider'
import ProfilePage from '../pages/ProfilePage'
import ChatPage from '../pages/ChatPage'
import HomePage from '../pages/HomePage'
import RecentPage from '../pages/RecentPage'
import WalletPage from '../pages/WalletPage'
import ArtifactsPage from '../pages/ArtifactsPage'
import NotificationsPage from '../pages/NotificationsPage'
import NotificationSettingsPage from '../pages/NotificationSettingsPage'
import { isConversationId } from '../services/chatApi'
import { navigate } from './routes'
import type { ProtectedDestination } from './routes'
import '../styles/chat.css'

// One conversation, one saved-chat list and one Assistant UI runtime are shared by the protected destinations.

export default function ApplicationRoutes({ path, onLogout }: {
  path: ProtectedDestination
  onLogout: () => void
}) {
  const auth = useAuth()
  const sessionRejected = () => { void auth.retry({ background: true }) }
  const list = useConversationList(undefined, sessionRejected)
  // A new chat appears at the top of the history as soon as its first answer arrives.
  const conversation = useConversation(undefined, sessionRejected, {
    onAnswered: answered => list.insert(answered.conversationId, answered.question, answered.at),
    onGone: id => list.forget(id),
  })
  const runtime = useGovRuntime(conversation)
  const { reset } = conversation
  const { clear } = list
  const owner = useRef<string | null>(null)

  useLayoutEffect(() => {
    if (auth.state.status === 'authenticated') {
      if (owner.current !== null && owner.current !== auth.state.session.userId) {
        reset()
        clear()
      }
      owner.current = auth.state.session.userId
    } else if (auth.state.status !== 'checking') {
      owner.current = null
      reset()
      clear()
    }
  }, [auth.state, reset, clear])

  // /app/chat?c=<id> opens that saved chat, from history, Recent chats or Back/Forward.
  const requested = path === '/app/chat' ? new URLSearchParams(location.search).get('c') : null
  const { open, openedId } = conversation
  useEffect(() => {
    if (isConversationId(requested) && requested !== openedId) open(requested)
  }, [open, openedId, requested])

  const openChat = () => navigate('/app/chat')
  const openSaved = (id: string) => navigate(`/app/chat?c=${id}`)
  const newChat = () => {
    reset()
    navigate('/app/home')
  }
  const page = path === '/app/profile' ? 'profile' : path === '/app/wallet' ? 'wallet' : path === '/app/artifacts' ? 'artifacts' : path === '/app/notifications/settings' ? 'notification-settings'
    : path === '/app/notifications' ? 'notifications'
      : path === '/app/chat' ? 'chat' : path === '/app/recent' ? 'recent' : 'home'
  // The sidebar's recent-chats list reads the shared saved-chat list.
  const recent: RecentChats = {
    items: list.items,
    state: list.load.status === 'error' ? (list.load.kind === 'missing' ? 'missing' : 'error') : list.load.status,
    activeId: conversation.activeId,
    load: list.ensure,
    open: openSaved,
  }
  const identity = auth.state.status === 'authenticated' ? auth.state.session.userId : 'none'

  return (
    <ProtectedRoute destination={path}>

      {/* Remount on identity changes so one citizen cannot retain another's inbox. */}

      <NotificationProvider key={identity}>
        <AssistantRuntimeProvider runtime={runtime}>
          <ApplicationPageLayout
            page={page}
            onLogout={onLogout}
            onNewChat={newChat}
            recent={recent}
          >
            {page === 'profile' ? <ProfilePage /> : page === 'notifications' ? <NotificationsPage />
              : page === 'notification-settings' ? <NotificationSettingsPage />
                : page === 'chat' ? <ChatPage conversation={conversation} />
                  : page === 'wallet' ? <WalletPage />
                  : page === 'artifacts' ? <ArtifactsPage />
                  : page === 'recent' ? <RecentPage list={list} onNewChat={newChat} />
                    : <HomePage conversation={conversation} onOpenChat={openChat} />}
          </ApplicationPageLayout>
        </AssistantRuntimeProvider>
      </NotificationProvider>
    </ProtectedRoute>
  )
}
