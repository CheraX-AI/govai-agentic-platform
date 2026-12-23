// Shows the stored photos of one document from private blob URLs.
import { useEffect, useState } from 'react'
import { getDocumentImage } from '../../services/documentApi'
import type { WalletDocument } from '../../services/documentApi'
import { documentShort } from '../../documents/labels'

type Photos = { front?: string; back?: string }

export function DocumentPreview({ document, service = getDocumentImage }: {
  document: WalletDocument
  service?: (id: string, side: 'front' | 'back', signal: AbortSignal) => Promise<Blob>
}) {
  const [photos, setPhotos] = useState<Photos>()
  const [failed, setFailed] = useState(false)
  const { id, documentType } = document

  useEffect(() => {
    const controller = new AbortController()
    const urls: string[] = []
    // A photo that arrives after the preview closed is never turned into a URL
    const keep = (blob: Blob) => {
      if (controller.signal.aborted) return undefined
      const url = URL.createObjectURL(blob)
      urls.push(url)
      return url
    }
    void (async () => {
      try {
        const front = keep(await service(id, 'front', controller.signal))
        if (!front) return
        let back: string | undefined
        if (documentType === 'nic') {
          // A missing back side is normal; it is simply not shown
          try { back = keep(await service(id, 'back', controller.signal)) } catch { /* no back */ }
        }
        if (!controller.signal.aborted) setPhotos({ front, back })
      } catch {
        if (!controller.signal.aborted) setFailed(true)
      }
    })()
    return () => { controller.abort(); urls.forEach(url => URL.revokeObjectURL(url)) }
  }, [id, documentType, service])

  if (failed) return <p className="wallet-error" role="alert">The photo is not available.</p>
  if (!photos) return <p role="status">Loading photo…</p>
  const name = documentShort[documentType]
  return (
    <div className="wallet-preview">
      <figure><img src={photos.front} alt={`Front side of your ${name}`} /><figcaption>Front</figcaption></figure>
      {photos.back && <figure><img src={photos.back} alt={`Back side of your ${name}`} /><figcaption>Back</figcaption></figure>}
    </div>
  )
}
