import assert from 'node:assert/strict'
import { validateRegistration } from '../src/validation/registrationValidation.ts'
const base = { fullName: 'Synthetic Test', nic: '123456789v', phone: '0771234567', email: 'test@example.test', accepted: true }
const check = (password, confirmation) => validateRegistration({ ...base, password, confirmation })
for (const password of ['abcdef1!', 'abcdef1' + String.fromCodePoint(0x1f600), ' abcdef1! ']) assert.deepEqual([check(password, password).password, check(password, password).confirmation], [undefined, undefined])
assert.ok(check('abcdef1!', '').confirmation)
assert.ok(check('abcdef1!', 'different').confirmation)
assert.ok(check(' abcdef1!', 'abcdef1!').confirmation)
console.log('PASS registration password confirmation: required, exact match, whitespace kept, Unicode passwords')
