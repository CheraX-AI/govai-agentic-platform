// Chat message and service types shared by the conversation state and its UI.
import type { ChatReply } from '../services/chatApi'
import type { Block } from '../../../shared/chat/blocks.ts'

export type {
  Block, BlockType, TextBlock, StepsBlock, DocumentChecklistBlock, OfficeDetailsBlock, DownloadBlock,
  FeesBlock, ClarificationBlock, NoticeBlock, FollowUpQuestionsBlock, ApplicationDraftBlock,
} from '../../../shared/chat/blocks.ts'

// blocks are validated structured blocks; text stays the fallback when none are valid.
export type Message = {
  id: string
  sender: 'citizen' | 'ai'
  text: string
  createdAt: number
  blocks?: Block[]
}

// The UI accepts either the existing gateway service or an explicitly injected fixture.
// conversationId is the app's ID for the chat; messageId is the same on every retry of one question.

export type ChatService = (
  message: string,
  signal: AbortSignal,
  conversationId?: string,
  messageId?: string,
  onText?: (text: string) => void,
) => Promise<ChatReply>
