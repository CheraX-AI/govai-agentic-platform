export type HandbookOfficeCardData = {
  id: string; name: string; address: string; hours: string; phone: string; email: string
  location_status: 'address_only'
  source: { title: string; pages: number[]; version: string; recorded_date: string }
}

export type HandbookRegionalOffice = {
  id: string; name: string; address: string; phone: string; email: string
  location_status: 'address_only'
  source: { title: string; pages: number[]; version: string; recorded_date: string }
}

export type HandbookContactCardData = {
  id: string; name: string; subtitle: string
  contacts: { id: string; kind: 'phone' | 'email'; value: string; label: string }[]
  source: { title: string; pages: number[]; version: string; recorded_date: string }
}

export type HandbookWebsiteCardData = {
  id: string; title: string; description: string; organization: string; url: string
  source: { title: string; pages: number[]; version: string; recorded_date: string }
}

export type HandbookDocumentCardData = {
  id: string; title: string; code: string; file_type: 'PDF'; language: 'English'; url: string; submission?: string
  source: { title: string; pages: number[]; version: string; recorded_date: string }
}
