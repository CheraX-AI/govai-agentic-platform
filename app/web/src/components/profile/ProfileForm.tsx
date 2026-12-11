import { useState } from 'react'
import type { ReactNode } from 'react'
import type { ProfileController } from '../../profile/useProfile'

// Profile details as label/value rows; Edit turns the editable rows into inputs.
export function ProfileForm({ model }: { model: ProfileController }) {
  const { profile, draft, busy, today, dirty, needsReload, change, address, save, cancel } = model
  const [editing, setEditing] = useState(false)
  const [revision, setRevision] = useState(profile?.revision)

  // A successful save brings a new revision: close the editor unless edits are still pending.
  if (profile && profile.revision !== revision) {
    setRevision(profile.revision)
    if (!dirty) setEditing(false)
  }
  if (!profile || !draft) return null

  const text = (id: string, value: string, onChange: (value: string) => void, extra: Record<string, string> = {}) =>
    <input id={id} value={value} onChange={event => onChange(event.target.value)} autoComplete="off" {...extra} />

  return (
    <form
      className="profile-details"
      onSubmit={event => {
        event.preventDefault()
        void save()
      }}
    >
      <fieldset disabled={busy}>
        <legend className="sr-only">Your personal information</legend>

        <Section
          title="Personal details"
          action={!editing && (
            <button type="button" className="profile-edit" disabled={needsReload} onClick={() => setEditing(true)}>Edit</button>
          )}
        >
          <Row label="Full name">{profile.full_name}</Row>
          <Row label="Name in Sinhala" id={editing ? 'profile-name-si' : undefined}>
            {editing ? text('profile-name-si', draft.name_si, value => change('name_si', value), { lang: 'si' }) : shown(profile.name_si)}
          </Row>
          <Row label="Name in Tamil" id={editing ? 'profile-name-ta' : undefined}>
            {editing ? text('profile-name-ta', draft.name_ta, value => change('name_ta', value), { lang: 'ta' }) : shown(profile.name_ta)}
          </Row>
          <Row label="NIC number">{profile.nic}</Row>
          <Row label="Date of birth" id={editing ? 'profile-dob' : undefined}>
            {editing ? (
              <input id="profile-dob" type="date" min="0001-01-01" max={today} value={draft.date_of_birth} onChange={event => change('date_of_birth', event.target.value)} autoComplete="bday" />
            ) : shown(formatDate(profile.date_of_birth))}
          </Row>
          <Row label="Gender" id={editing ? 'profile-gender' : undefined}>
            {editing ? (
              <select id="profile-gender" value={draft.gender} onChange={event => change('gender', event.target.value)}>
                <option value="">Select gender</option>
                <option value="male">Male</option>
                <option value="female">Female</option>
              </select>
            ) : shown(profile.gender === 'male' ? 'Male' : profile.gender === 'female' ? 'Female' : '')}
          </Row>
        </Section>

        <Section title="Contact details">
          <Row label="Mobile number">{profile.mobile_number}</Row>
          <Row label="Email">{shown(profile.email ?? '')}</Row>
        </Section>

        <Section title="Address">
          <Row label="Address line 1" id={editing ? 'profile-address-1' : undefined}>
            {editing ? text('profile-address-1', draft.address.line1, value => address('line1', value), { autoComplete: 'address-line1' }) : shown(profile.address.line1)}
          </Row>
          <Row label="Address line 2" id={editing ? 'profile-address-2' : undefined}>
            {editing ? text('profile-address-2', draft.address.line2, value => address('line2', value), { autoComplete: 'address-line2', placeholder: 'Optional' }) : shown(profile.address.line2)}
          </Row>
          <Row label="City" id={editing ? 'profile-city' : undefined}>
            {editing ? text('profile-city', draft.address.city, value => address('city', value), { autoComplete: 'address-level2' }) : shown(profile.address.city)}
          </Row>
        </Section>

        {editing && (
          <div className="profile-form-actions">
            <p>Your registered name, NIC, mobile number and email cannot be changed here.</p>
            <button type="button" onClick={() => { cancel(); setEditing(false) }}>Cancel</button>
            <button className="profile-primary" type="submit" disabled={!dirty || needsReload}>
              {busy ? 'Saving…' : 'Save changes'}
            </button>
          </div>
        )}
      </fieldset>
    </form>
  )
}

function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="profile-section" aria-label={title}>
      <div className="profile-section-heading">
        <h2>{title}</h2>
        {action}
      </div>
      <dl>{children}</dl>
    </section>
  )
}

function Row({ label, id, children }: { label: string; id?: string; children: ReactNode }) {
  return (
    <div className="profile-row">
      <dt>{id ? <label htmlFor={id}>{label}</label> : label}</dt>
      <dd>{children}</dd>
    </div>
  )
}

// Empty values read as "Not provided" rather than a blank row.
function shown(value: string) {
  return value.trim() ? value : <span className="profile-empty">Not provided</span>
}

function formatDate(value: string) {
  const [year, month, day] = value.split('-').map(Number)
  if (!year || !month || !day) return ''
  return new Date(year, month - 1, day).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
}
