import { useState } from 'react'
import { Icon } from './Icon'
import { InputField } from './InputField'
import type { InputFieldProps } from './InputField'

export function PasswordField({ label = 'Password', ...props }: Omit<InputFieldProps, 'label' | 'icon' | 'type' | 'trailing'> & { label?: string }) {
  const [visible, setVisible] = useState(false)
  const hasText = String(props.value ?? '') !== ''
  // A submission or a cleared field conceals the password again.
  if ((props.disabled || !hasText) && visible) setVisible(false)
  return <InputField {...props} label={label} icon="lock" type={visible ? 'text' : 'password'}
    trailing={hasText && <button type="button" className="icon-button" disabled={props.disabled}
      aria-label={`${visible ? 'Hide' : 'Show'} ${label.toLowerCase()}`} aria-pressed={visible}
      onClick={() => setVisible(!visible)}><Icon name="eye" /></button>} />
}
