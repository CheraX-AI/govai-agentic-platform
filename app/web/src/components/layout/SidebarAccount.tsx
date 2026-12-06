import { useEffect, useId, useRef, useState } from 'react'
import { Icon } from '../Icon'
import { NotificationBell } from '../notifications/NotificationBell'
import { ProfileSettingsIcon } from '../profile/ProfileSettingsIcon'
import { useTheme } from '../../theme/theme'

// Bottom-left account row: notifications bell and the settings menu.

// Settings without a page yet, listed in the order of the full settings menu.
const soon = [
  ['security', 'Security and login'],
  ['subscription', 'Subscription'],
  ['payment', 'Payments and billing'],
  ['language', 'Language'],
] as const

function SoonItem({ icon, label }: { icon: string; label: string }) {
  return (
    <button type="button" role="menuitem" disabled aria-disabled="true" title="Not available yet">
      <ProfileSettingsIcon name={icon} />{label}<span className="sidebar-account-menu-soon">Soon</span>
    </button>
  )
}

export function SidebarAccount({ onLogout, preview = false }: { onLogout: () => void; preview?: boolean }) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const menuId = useId()
  const { theme, toggle } = useTheme()

  useEffect(() => {
    if (!open) return
    root.current?.querySelector<HTMLElement>('.sidebar-account-menu [role="menuitem"]')?.focus()
    function dismiss(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    function escape(event: globalThis.KeyboardEvent) {
      if (event.key !== 'Escape') return
      event.preventDefault()
      setOpen(false)
      trigger.current?.focus()
    }
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  return (
    <div
      className="sidebar-account"
      ref={root}
      onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false)
      }}
    >
      {open && <div
        id={menuId}
        className="sidebar-account-menu"
        role="menu"
        aria-label="Account"
      >
        <div className="sidebar-account-menu-header" aria-hidden="true">
          <span className="user-avatar">G</span>
          <span><strong>GovAI user</strong><small>Citizen account</small></span>
        </div>
        <a role="menuitem" href="/app/profile" onClick={() => setOpen(false)}>
          <ProfileSettingsIcon name="profile" />Profile
        </a>
        {soon.slice(0, 3).map(([icon, label]) => <SoonItem key={label} icon={icon} label={label} />)}
        <a role="menuitem" href="/app/notifications/settings" onClick={() => setOpen(false)}>
          <ProfileSettingsIcon name="notifications" />Notifications
        </a>
        {soon.slice(3).map(([icon, label]) => <SoonItem key={label} icon={icon} label={label} />)}
        <button type="button" role="menuitem" onClick={toggle}>
          <ProfileSettingsIcon name="appearance" />Appearance
          <span className="sidebar-account-menu-value">{theme === 'dark' ? 'Dark' : 'Light'}</span>
        </button>
        <hr />
        <button type="button" role="menuitem" className="sidebar-account-logout" onClick={() => { setOpen(false); onLogout() }}>
          <ProfileSettingsIcon name="logout" />Sign out
        </button>
      </div>}
      <span className="user-avatar" aria-hidden="true">G</span>
      <strong>GovAI user</strong>
      {preview ? <button type="button" disabled aria-label="Notifications unavailable in design preview"><Icon collection="shell" name="notifications" /></button> : <NotificationBell onOpen={() => setOpen(false)} />}
      <span className="sidebar-account-divider" aria-hidden="true" />
      <button
        ref={trigger}
        type="button"
        className="sidebar-account-icon sidebar-account-settings"
        aria-label="Account settings"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen(previous => !previous)}
      ><Icon collection="shell" name="settings" /></button>
    </div>
  )
}
