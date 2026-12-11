import { useEffect } from 'react'
import type { ReactNode } from 'react'
import { ApplicationLayout } from './ApplicationLayout'
import type { ApplicationPage } from './Sidebar'
import type { RecentChats } from './SidebarRecent'

export function ApplicationPageLayout({
  page,
  onLogout,
  children,
  onNewChat,
  recent,
}: {
  page: ApplicationPage
  onLogout: () => void
  children: ReactNode
  onNewChat?: () => void
  recent?: RecentChats
}) {

  // Path navigation does not reload the document, so move focus to its new content.

  useEffect(() => {
    document.getElementById('application-content')?.focus()
  }, [page])

  return (
    <ApplicationLayout
      page={page}
      onLogout={onLogout}
      onNewChat={onNewChat}
      recent={recent}
    >
      {children}
    </ApplicationLayout>
  )
}
