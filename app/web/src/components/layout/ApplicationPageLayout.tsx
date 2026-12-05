import { useEffect } from 'react'
import type { ReactNode } from 'react'
import { ApplicationLayout } from './ApplicationLayout'
import type { ApplicationPage } from './Sidebar'

export function ApplicationPageLayout({
  page,
  onLogout,
  children,
  onNewChat,
}: {
  page: ApplicationPage
  onLogout: () => void
  children: ReactNode
  onNewChat?: () => void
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
    >
      {children}
    </ApplicationLayout>
  )
}
