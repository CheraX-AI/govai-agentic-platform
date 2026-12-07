import { useTheme } from '../../theme/theme'

// Slim bar above the page: on narrow screens a round menu button, the GovAI title and a round theme button.
export function TopBar({ onOpenMenu }: { onOpenMenu: (opener: HTMLElement) => void }) {
  const { theme, toggle } = useTheme()
  const dark = theme === 'dark'
  return (
    <header className="top-bar-slim">
      <button
        className="menu-toggle"
        type="button"
        aria-haspopup="dialog"
        aria-controls="mobile-navigation"
        aria-label="Menu"
        title="Menu"
        onClick={event => onOpenMenu(event.currentTarget)}
      >
        <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
          <path d="M4 7h16M4 12h16M4 17h16" />
        </svg>
      </button>
      <span className="top-bar-brand" aria-hidden="true">
        <strong>GovAI</strong>
        <small>Sri Lankan Government Services</small>
      </span>
      <button
        type="button"
        className="theme-toggle"
        aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
        title={dark ? 'Light theme' : 'Dark theme'}
        onClick={toggle}
      >
        {dark ? (
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
          </svg>
        ) : (
          <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
          </svg>
        )}
      </button>
    </header>
  )
}
