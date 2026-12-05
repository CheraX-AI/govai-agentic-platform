import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { AuthLayout } from '../components/auth/AuthLayout'
import { InputField } from '../components/InputField'
import { Button } from '../components/Button'
import { StatusMessage } from '../components/StatusMessage'
import { validateRecovery } from '../validation/recoveryValidation'
import { requestRecovery } from '../services/recoveryApi'
import type { RecoveryReceipt } from '../services/recoveryApi'
import '../styles/recovery.css'

export default function ForgotPasswordPage({ onReceived }: { onReceived: (receipt: RecoveryReceipt) => void }) {
  const [nic, setNic] = useState('')
  const [touched, setTouched] = useState({ nic: false })
  const [failure, setFailure] = useState('')
  const [status, setStatus] = useState<'idle' | 'pending' | 'error'>('idle')
  const mounted = useRef(false)
  const heading = useRef<HTMLHeadingElement>(null)
  const submitting = useRef(false)
  const form = useRef<HTMLFormElement>(null)
  useEffect(() => { mounted.current = true; heading.current?.focus(); return () => { mounted.current = false } }, [])
  const errors = validateRecovery(nic)
  const pending = status === 'pending'
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting.current) return
    setTouched({ nic: true })
    setStatus('idle')
    if (errors.nic) {
      form.current?.querySelector<HTMLInputElement>('#recovery-nic')?.focus()
      return
    }
    setNic(nic.trim())
    submitting.current = true
    setStatus('pending')
    try {
      const result = await requestRecovery(nic)
      if (!mounted.current) return
      onReceived(result)
    } catch (error) { if (mounted.current) { setFailure(error instanceof Error ? error.message : 'Recovery is unavailable.'); setStatus('error') } }
    finally { submitting.current = false }
  }
  return <AuthLayout headingId="recovery-heading" formProps={{ ref: form, noValidate: true, onSubmit: submit, 'aria-busy': pending }}>
    <div className="heading"><h1 id="recovery-heading" tabIndex={-1} ref={heading}>Reset your password</h1><p>Enter your NIC number and we will email a password reset link to the verified email address on your account.</p></div>
    <InputField id="recovery-nic" label="NIC number" icon="register-nic" required autoCapitalize="none" spellCheck={false} placeholder="e.g. 200012345678 or 991234567V" value={nic} disabled={pending} error={touched.nic ? errors.nic : undefined} onChange={event => { setNic(event.target.value); setStatus('idle') }} onBlur={() => { setNic(nic.trim()); setTouched(previous => ({ ...previous, nic: true })) }} />
    <Button type="submit" pending={pending}>{pending ? 'Sending request...' : 'Send reset link'}</Button>
    {pending && <StatusMessage kind="pending">Requesting your reset link...</StatusMessage>}
    {status === 'error' && <StatusMessage kind="error">{failure}</StatusMessage>}
    <a className="recovery-back" href="/login">Back to log in</a>
  </AuthLayout>
}
