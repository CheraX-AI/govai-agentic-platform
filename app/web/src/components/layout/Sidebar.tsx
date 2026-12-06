import { NavigationItem } from './NavigationItem'
import { Icon } from '../ui/Icon'
import { SidebarAccount } from './SidebarAccount'

export type ApplicationPage =
  | 'home' | 'recent' | 'chat' | 'profile' | 'notifications' | 'notification-settings'

export function Sidebar({ page, onLogout, onNewChat, conversationAvailable, preview = false }: {
  preview?: boolean
  page: ApplicationPage
  onLogout: () => void
  onNewChat?: () => void
  conversationAvailable?: boolean
}) {
  return (
    <nav className="application-sidebar" aria-label="Application">
      <a className="sidebar-brand" href="/app/home" aria-label="GovAI home">
        <img src="/assets/figma/shell/emblem.png" width="57" height="48" alt="" />
        <span className="sidebar-brand-divider" />
        <span className="sidebar-brand-text">
          <span className="wordmark"><span>Gov</span><span>AI</span></span>
          <small>Government Assistant</small>
        </span>
      </a>
      <p className="sidebar-section-label">Workspace</p>
      <div className="primary-navigation">
        <NavigationItem
          label="New chat"
          icon="new-chat"
          href="/app/home"
          onClick={onNewChat}
          newChat
          active={page === 'home'}
        />
        {conversationAvailable && (
          <NavigationItem
            label="Current conversation"
            icon="message"
            href="/app/chat"
            active={page === 'chat'}
          />
        )}
        <NavigationItem
          label="Recent chats"
          icon={page === 'recent' ? 'recent-active' : 'recent'}
          href="/app/recent"
          active={page === 'recent'}
        />
        <NavigationItem label="My requests" icon="requests" />
        <NavigationItem label="Services" icon="services" />
        <NavigationItem label="Artifacts" icon="artifacts" />
      </div>
      <div className="sidebar-utilities">
        <NavigationItem label="Help & support" icon="help" />
        <NavigationItem label="Settings" icon="settings" href="/app/profile" active={page === 'profile'} />
        <div className="sidebar-plan-card" aria-label="GovAI Plus">
          <span className="crown-tile"><Icon collection="shell" name="crown" /></span>
          <span><strong>GovAI Plus</strong><small>Plan details unavailable</small></span>
          <button type="button" disabled title="Plan management is not available yet">Manage</button>
        </div>
        <SidebarAccount onLogout={onLogout} preview={preview} />
      </div>
    </nav>
  )
}
