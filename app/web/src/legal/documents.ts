// The public legal documents, their addresses and link labels.
import { cookiePolicy } from './cookiePolicy'
import { privacyPolicy } from './privacyPolicy'
import { termsOfService } from './termsOfService'
import type { LegalDocument, LegalPath } from './types'

export const legalDocuments: Record<LegalPath, LegalDocument> = {
  '/privacy': privacyPolicy,
  '/terms': termsOfService,
  '/cookies': cookiePolicy,
}

export const legalLinks: { path: LegalPath; label: string }[] = [
  { path: '/privacy', label: 'Privacy Policy' },
  { path: '/terms', label: 'Terms of Service' },
  { path: '/cookies', label: 'Cookie Policy' },
]

export function isLegalPath(path: string): path is LegalPath {
  return Object.hasOwn(legalDocuments, path)
}
