import { useRef } from 'react'
import type { ProfileController } from '../../profile/useProfile'

// Profile header: photo with camera button, registered name, verified badge and email.
export function ProfileHeader({ model }: { model: ProfileController }) {
  const fileInput = useRef<HTMLInputElement>(null)
  const {
    profile, busy, needsReload, imageUrl, selection, photoError, initials,
    choosePhoto, uploadPhoto, cancelPhoto, retryPhoto, reportPhotoError,
  } = model
  if (!profile) return null
  const pick = () => fileInput.current?.click()
  return (
    <header className="profile-hero">
      <div className="profile-avatar-wrap">
        <div className="profile-avatar">
          {imageUrl ? (
            <img
              src={imageUrl}
              alt={selection ? 'Selected profile photo preview' : 'Your profile photo'}
              onError={() => reportPhotoError('The selected image cannot be displayed. Choose another JPEG or PNG.')}
            />
          ) : <span>{initials}</span>}
        </div>
        <button className="profile-camera-button" type="button" aria-label="Change profile photo" title="Change photo (JPG or PNG, up to 2 MiB)" disabled={busy || needsReload} onClick={pick}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
            <path d="M8 5 10 3h4l2 2h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Z" />
            <circle cx="12" cy="12" r="4" />
          </svg>
        </button>
        <input
          ref={fileInput}
          className="sr-only"
          type="file"
          accept="image/jpeg,image/png"
          aria-label="Choose profile photo"
          disabled={busy || needsReload}
          onChange={event => {
            const file = event.target.files?.[0]
            event.target.value = ''
            if (file) choosePhoto(file)
          }}
        />
      </div>
      <h1 id="profile-name" className="profile-name">
        {profile.full_name}
        <svg className="profile-verified" viewBox="0 0 24 24" aria-label="Verified account" role="img">
          <path fill="currentColor" d="m12 1.5 2.6 1.9 3.2-.1 1 3.1 2.6 1.9-1 3.1 1 3.1-2.6 1.9-1 3.1-3.2-.1L12 22.5l-2.6-1.9-3.2.1-1-3.1-2.6-1.9 1-3.1-1-3.1 2.6-1.9 1-3.1 3.2.1Z" />
          <path d="m8.2 12.2 2.6 2.6 5-5.2" fill="none" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </h1>
      <p className="profile-email">{profile.email ?? 'No email on file'}</p>
      {selection && (
        <div className="profile-photo-actions">
          <span>New photo selected. It is not saved yet.</span>
          <button type="button" className="profile-primary" disabled={busy || needsReload} onClick={() => void uploadPhoto()}>Upload photo</button>
          <button type="button" disabled={busy} onClick={cancelPhoto}>Cancel</button>
        </div>
      )}
      {photoError && (
        <div className="profile-photo-error" role="alert">
          {photoError}{' '}
          {profile.photo_url && !selection && <button type="button" disabled={busy} onClick={retryPhoto}>Retry photo</button>}
        </div>
      )}
    </header>
  )
}
