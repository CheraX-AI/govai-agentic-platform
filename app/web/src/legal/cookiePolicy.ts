// Cookie Policy: the cookies and browser storage GovAI actually uses.
import { contactSection, LEGAL_UPDATED } from './operator'
import type { LegalDocument } from './types'

export const cookiePolicy: LegalDocument = {
  title: 'Cookie Policy',
  updated: LEGAL_UPDATED,
  summary: 'GovAI uses only the cookies and browser storage it needs to sign you in securely and remember your display preference. We do not use advertising, analytics or tracking cookies, and no third-party cookies are set.',
  sections: [
    {
      id: 'what-are-cookies',
      heading: 'What cookies and browser storage are',
      paragraphs: [
        'Cookies are small files a website saves in your browser. Browser storage (local storage and session storage) works in a similar way and lets a website remember information on your device. This policy covers both.',
      ],
    },
    {
      id: 'what-we-use',
      heading: 'What GovAI uses',
      paragraphs: [
        'Everything below is strictly necessary for GovAI to work securely, or remembers a choice you made. None of it is used to track you or build a profile of you.',
      ],
      table: {
        caption: 'Cookies and browser storage used by GovAI',
        columns: ['Name', 'Type', 'Purpose', 'How long it lasts'],
        rows: [
          ['__Host-govai_session', 'Cookie, strictly necessary', 'Keeps you signed in securely. It cannot be read by scripts on the page and is sent only over encrypted connections to GovAI.', 'Until you log out, your browser session ends or your session expires'],
          ['govai-web-tab-session', 'Session storage, strictly necessary', 'Protects actions in this browser tab against cross-site request forgery.', 'Until you log out or close the tab'],
          ['govai-web-session-changed', 'Local storage, strictly necessary', 'Lets your other open GovAI tabs know when you sign in or out. It holds only a random value.', 'Until you clear your browser data'],
          ['govai-theme', 'Local storage, preference', 'Remembers whether you chose the light or dark theme.', 'Until you change it or clear your browser data'],
        ],
      },
    },
    {
      id: 'sign-in-service',
      heading: 'Email verification links',
      paragraphs: [
        'When you open an email verification link, it is handled by GovAI’s secure sign-in system (Keycloak), which runs on our own servers. It may set its own strictly necessary cookies while you complete that step. These are used only for that step and not for tracking.',
      ],
    },
    {
      id: 'not-used',
      heading: 'What we do not use',
      items: [
        'No advertising or marketing cookies.',
        'No analytics or tracking cookies, and no third-party cookies.',
        'No social media plugins or embedded content that sets cookies.',
      ],
    },
    {
      id: 'managing',
      heading: 'Managing cookies',
      paragraphs: [
        'Because GovAI uses only strictly necessary cookies and storage, we do not ask for cookie consent. You can block or delete cookies and browser storage in your browser settings, but you will then not be able to sign in to GovAI.',
      ],
    },
    {
      id: 'changes',
      heading: 'Changes to this policy',
      paragraphs: [
        'If we change the cookies or storage GovAI uses, we will update this policy and the date at the top. We will ask for your consent before using any cookie that is not strictly necessary.',
      ],
    },
    contactSection('this policy'),
  ],
}
