// Synthetic tab ownership for Node-only transport fixtures. Never imported by application code.
if (typeof globalThis.sessionStorage === 'undefined') {
  const values = new Map([['govai-web-tab-session', 'A'.repeat(43)]])
  globalThis.sessionStorage = {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, String(value)),
    removeItem: key => values.delete(key),
  }
}
