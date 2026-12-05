import { useCallback } from 'react'
import { useAuth } from '../auth/AuthContext'
import { useProfile } from '../profile/useProfile'
import { ProfileHeader } from '../components/profile/ProfileHeader'
import { ProfileForm } from '../components/profile/ProfileForm'
import '../styles/profile.css'

export default function ProfilePage() {
  const { retry } = useAuth()
  const sessionRejected = useCallback(() => { void retry({ background: true }) }, [retry])
  const model = useProfile(sessionRejected)
  const { profile, draft, busy, error, notice, needsReload, retryLoad, reload } = model
  return (
    <section className="profile-page" aria-labelledby={profile ? 'profile-name' : 'profile-loading-heading'}>
      <div className="profile-body" aria-busy={busy || (!profile && !error)}>
        {!profile || !draft ? (
          <div className="profile-loading">
            <h1 id="profile-loading-heading" className="sr-only">Profile</h1>
            {error ? (
              <>
                <p role="alert">{error}</p>
                <button type="button" onClick={retryLoad}>
                  Try again
                </button>
              </>
            ) : (
              <p role="status">Loading your personal information…</p>
            )}
          </div>
        ) : (
          <>
            <ProfileHeader model={model} />
            {error && (
              <div className="profile-alert" role="alert">
                {error}
              </div>
            )}
            {notice && (
              <p className="profile-notice" role="status">
                {notice}
              </p>
            )}
            {needsReload && (
              <div className="profile-reconcile">
                <p>Your edits are still here. Load the latest saved profile before continuing.</p>
                <button type="button" disabled={busy} onClick={() => void reload(true)}>
                  Load latest and keep my edits
                </button>
                <button type="button" disabled={busy} onClick={() => void reload(false)}>
                  Discard edits and load latest
                </button>
              </div>
            )}
            <ProfileForm model={model} />
          </>
        )}
      </div>
    </section>
  )
}
