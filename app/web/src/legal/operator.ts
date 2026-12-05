// Who operates GovAI and how to reach them; shared by every legal document.
import type { LegalSection } from './types'

export const LEGAL_UPDATED = '5 December 2026'

export const TEAM = 'CheraX'

export const CONTACT_EMAIL = 'cherax628@gmail.com'

export const OPERATOR = `${TEAM}, the GovAI project team at the Faculty of Engineering, University of Ruhuna, Sri Lanka`

export function contactSection(subject: string): LegalSection {
  return {
    id: 'contact',
    heading: 'Contact us',
    paragraphs: [
      `If you have a question about ${subject}, or want to make a request about your information, contact ${TEAM}, the GovAI team:`,
    ],
    email: CONTACT_EMAIL,
    items: [
      'Post: CheraX (GovAI), Faculty of Engineering, University of Ruhuna, Hapugala, Galle, Sri Lanka.',
      'Please write from, or include, the email address registered to your GovAI account so we can find your request. We will never ask for your password.',
    ],
  }
}
