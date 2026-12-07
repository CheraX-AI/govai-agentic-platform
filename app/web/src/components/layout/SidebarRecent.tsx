// Sidebar "Recent chats": the label opens the full history page, the arrow lists recent chats below it.
import { useId, useState } from 'react'
import type { MouseEvent } from 'react'
import { NavigationItem } from './NavigationItem'
import '../../styles/sidebarRecent.css'

export type RecentChats = {
  items: { id: string; title: string }[]
  state: 'idle' | 'loading' | 'ready' | 'missing' | 'error'
  activeId?: string
  load: () => void
  open: (id: string) => void
}

const SHOWN = 10

export function SidebarRecent({ active, recent }: { active: boolean; recent: RecentChats }) {
  const [expanded, setExpanded] = useState(false)
  const listId = useId()

  function toggle() {
    if (!expanded) recent.load()
    setExpanded(value => !value)
  }

  function choose(event: MouseEvent<HTMLAnchorElement>, id: string) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    recent.open(id)
  }

  return (
    <div className="sidebar-recent">
      <div className="sidebar-recent-row">
        <NavigationItem label="Recent chats" icon={active ? 'recent-active' : 'recent'} href="/app/recent" active={active} />
        <button
          type="button"
          className="sidebar-recent-toggle"
          aria-expanded={expanded}
          aria-controls={listId}
          aria-label={expanded ? 'Hide recent chats' : 'Show recent chats'}
          title={expanded ? 'Hide recent chats' : 'Show recent chats'}
          onClick={toggle}
        >
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M9 6l6 6-6 6" />
          </svg>
        </button>
      </div>
      {expanded && (
        <div id={listId} className="sidebar-recent-list">
          {recent.state === 'loading' && <p className="sidebar-recent-note" role="status">Loading chats…</p>}
          {recent.state === 'missing' && <p className="sidebar-recent-note">History is not available yet.</p>}
          {recent.state === 'error' && <p className="sidebar-recent-note" role="alert">Chats could not be loaded.</p>}
          {recent.state === 'ready' && !recent.items.length && <p className="sidebar-recent-note">No chats yet.</p>}
          {recent.state === 'ready' && recent.items.length > 0 && (
            <ul aria-label="Recent chats">
              {recent.items.slice(0, SHOWN).map(item => (
                <li key={item.id}>
                  <a
                    href={`/app/chat?c=${item.id}`}
                    className={item.id === recent.activeId ? 'active' : undefined}
                    aria-current={item.id === recent.activeId ? 'page' : undefined}
                    title={item.title}
                    onClick={event => choose(event, item.id)}
                  >
                    {item.title}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
