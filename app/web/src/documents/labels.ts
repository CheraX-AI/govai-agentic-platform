// English labels for Wallet documents, application drafts, statuses, fields and the consent notice.
import type { DocumentStatus, DocumentType, DraftStatus } from '../services/documentApi'

export const documentLabel: Record<DocumentType, string> = {
  nic: 'National Identity Card (NIC)',
  birth_certificate: 'Birth certificate',
}
export const documentShort: Record<DocumentType, string> = { nic: 'NIC', birth_certificate: 'Birth certificate' }

export const statusLabel: Record<DocumentStatus, string> = {
  stored: 'Stored',
  pending: 'Reading…',
  processing: 'Reading…',
  completed: 'Ready for review',
  confirmed: 'Confirmed',
  failed: 'Failed',
  discarded: 'Discarded',
}

const fieldLabels: Record<string, string> = {
  nic_number: 'NIC number',
  full_name: 'Full name',
  date_of_birth: 'Date of birth',
  gender: 'Gender',
  place_of_birth: 'Place of birth',
  address_line_1: 'Address line 1',
  address_line_2: 'Address line 2',
  father_full_name: 'Father\'s full name',
  mother_full_name: 'Mother\'s full name',
  registration_district: 'Registration district',
  date_of_issue: 'Date of issue',
  certificate_number: 'Certificate number',
  date_of_registration: 'Date of registration',
}

export function fieldLabel(name: string) {
  if (fieldLabels[name]) return fieldLabels[name]
  const spaced = name.replace(/_/g, ' ')
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}

export function failureMessage(code?: string) {
  if (code === 'image_unreadable' || code === 'ocr_rejected') {
    return 'We couldn\'t read this photo. Discard it and upload a clearer photo taken in good light.'
  }
  if (code === 'processing_timeout' || code === 'agent_unavailable' || code === 'agent_error') {
    return 'Reading the document did not finish. Discard it and try again later.'
  }
  return 'We couldn\'t read this document. Discard it and try again.'
}

export const CONSENT_TEXT = 'GovAI keeps this photo encrypted. It is read only when you press Execute, or straight away when you upload it in a chat. The details it reads are saved to your profile only after you check and confirm them. The photo is deleted when you confirm or discard it, or automatically when it expires.'

// Must equal agent-service choices.UPLOAD_DONE_MESSAGE.
export const UPLOAD_DONE_MESSAGE = 'I uploaded and confirmed my document.'

export const formatDate = (time: number) => new Date(time).toLocaleDateString('en', { day: 'numeric', month: 'short', year: 'numeric' })

export const draftStatusLabel: Record<DraftStatus, string> = {
  incomplete: 'Draft: details missing',
  ready_for_review: 'Draft: ready for your review',
  reviewed: 'Confirmed by you',
}

// A readable name for a form ID such as "tin-registration".
export function formTitle(formId: string) {
  const spaced = formId.replace(/[-_.:]+/g, ' ').trim()
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}
