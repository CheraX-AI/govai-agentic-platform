import { useCallback, useEffect, useState } from 'react'

// Light/dark theme: saved per browser, dark by default.

export type Theme = 'light' | 'dark'

const storageKey = 'govai-theme'

function initialTheme(): Theme {
  try {
    const saved = localStorage.getItem(storageKey)
    if (saved === 'light' || saved === 'dark') return saved
  } catch { /* storage can be blocked; fall back to the default */ }
  return 'dark'
}

function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme
}

// Applied on load so the first paint already uses the saved theme.
applyTheme(initialTheme())

const changed = 'govai-theme-change'
const currentTheme = (): Theme => document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light'

// Every toggle (top bar or account menu) tells the others, so their icons stay in step.
export function useTheme() {
  const [theme, setTheme] = useState<Theme>(currentTheme)
  useEffect(() => {
    const sync = () => setTheme(currentTheme())
    addEventListener(changed, sync)
    return () => removeEventListener(changed, sync)
  }, [])
  const toggle = useCallback(() => {
    const next = currentTheme() === 'dark' ? 'light' : 'dark'
    applyTheme(next)
    try { localStorage.setItem(storageKey, next) } catch { /* not saved; still applies for this visit */ }
    dispatchEvent(new Event(changed))
  }, [])
  return { theme, toggle }
}
