// Holds the conversation ID for the open chat. It is never shown in the UI.
// The app creates it with the first question, so a retried first question reuses it
// instead of starting a second conversation. Each clear (New Chat, logout, rejected
// session) starts a new generation, so a reply to an earlier request cannot bring it back.

export type ConversationIdTracker = {
  current(): string | undefined
  ensure(): string
  snapshot(): number
  save(snapshot: number, id: string | undefined): boolean
  clear(): void
  adopt(id: string): void
}

export function createConversationIdTracker(): ConversationIdTracker {
  let id: string | undefined
  let generation = 0

  return {
    // The ID to send; undefined before the first question
    current: () => id,

    // The open chat's ID, created with the first question (crypto.randomUUID is a lowercase v4 UUID)
    ensure() {
      if (!id) id = crypto.randomUUID()
      return id
    },

    // Taken when a request starts and passed back to save() with its reply
    snapshot: () => generation,

    save(snapshot, returned) {
      // A reply from before the last clear belongs to a chat that is gone
      if (snapshot !== generation) return false
      if (returned) id = returned
      return true
    },

    clear() {
      id = undefined
      generation++
    },

    // Continues a saved chat: later questions are added to it
    adopt(saved) {
      id = saved
      generation++
    },
  }
}
