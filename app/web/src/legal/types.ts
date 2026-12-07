// Shape of the legal documents shown on the public policy pages.

export type LegalPath = '/privacy' | '/terms' | '/cookies'

export type LegalSection = {
  id: string
  heading: string
  paragraphs?: string[]
  email?: string
  items?: string[]
  table?: { caption: string; columns: string[]; rows: string[][] }
  note?: string
}

export type LegalDocument = {
  title: string
  updated: string
  summary: string
  sections: LegalSection[]
}
