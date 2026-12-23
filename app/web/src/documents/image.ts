// Checks a chosen document photo and shrinks very large ones before upload.
import { DocumentError, MAX_DOCUMENT_IMAGE_BYTES } from '../services/documentApi'

const SHRINK_ABOVE_BYTES = 4 * 1024 * 1024
const LONG_SIDE = 3000

export async function prepareDocumentImage(file: File): Promise<Blob> {
  if (file.type !== 'image/jpeg' && file.type !== 'image/png') throw new DocumentError(415, 'invalid_document')
  if (file.size <= SHRINK_ABOVE_BYTES) return file
  if (typeof createImageBitmap !== 'function' || typeof document === 'undefined') throw new DocumentError(413, 'image_too_large')
  try {
    const bitmap = await createImageBitmap(file)
    const scale = Math.min(1, LONG_SIDE / Math.max(bitmap.width, bitmap.height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(bitmap.width * scale))
    canvas.height = Math.max(1, Math.round(bitmap.height * scale))
    canvas.getContext('2d')?.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    bitmap.close?.()
    const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.9))
    if (blob && blob.size <= MAX_DOCUMENT_IMAGE_BYTES) return blob
  } catch { /* falls through to the size error */ }
  throw new DocumentError(413, 'image_too_large')
}
