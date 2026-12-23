import { NavigationItem } from './NavigationItem'
import { SidebarRecent } from './SidebarRecent'
import type { RecentChats } from './SidebarRecent'
import { SidebarAccount } from './SidebarAccount'

export type ApplicationPage =
  | 'home' | 'recent' | 'wallet' | 'artifacts' | 'chat' | 'profile' | 'notifications' | 'notification-settings'

export function Sidebar({ page, onLogout, onNewChat, recent, preview = false }: {
  preview?: boolean
  recent?: RecentChats
  page: ApplicationPage
  onLogout: () => void
  onNewChat?: () => void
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
      <h2 className="sidebar-section-label" id="sidebar-workspace">Workspace</h2>
      <div className="primary-navigation" role="group" aria-labelledby="sidebar-workspace">
        <NavigationItem
          label="New chat"
          icon="new-chat"
          href="/app/home"
          onClick={onNewChat}
          newChat
          active={page === 'home'}
        />
        {recent ? <SidebarRecent active={page === 'recent'} recent={recent} /> : (
          <NavigationItem
            label="Recent chats"
            icon={page === 'recent' ? 'recent-active' : 'recent'}
            href="/app/recent"
            active={page === 'recent'}
          />
        )}
        <NavigationItem
          label="Wallet"
          icon={page === 'wallet' ? 'wallet-active' : 'wallet'}
          href="/app/wallet"
          active={page === 'wallet'}
        />
        <NavigationItem label="My requests" icon="requests" />
        <NavigationItem label="Services" icon="services" />
        <NavigationItem label="Artifacts" icon="artifacts" href="/app/artifacts" active={page === 'artifacts'} />
      </div>
      <div className="sidebar-utilities">
        <SidebarAccount onLogout={onLogout} preview={preview} />
      </div>
    </nav>
  )
}
