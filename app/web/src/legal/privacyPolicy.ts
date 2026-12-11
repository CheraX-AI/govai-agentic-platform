// Privacy Policy: what GovAI collects, why, where it is kept and how it is protected.
import { contactSection, LEGAL_UPDATED, OPERATOR } from './operator'
import type { LegalDocument } from './types'

export const privacyPolicy: LegalDocument = {
  title: 'Privacy Policy',
  updated: LEGAL_UPDATED,
  summary: 'Your information is stored on our own servers at the University of Ruhuna, protected by encryption and secure sign-in, and never sold. The only outside service that receives your questions is the AI model that writes GovAI’s answers, and your account details are never sent to it.',
  sections: [
    {
      id: 'about',
      heading: 'About this policy',
      paragraphs: [
        `GovAI is operated by ${OPERATOR} (“GovAI”, “we”, “us”). This policy explains what personal information we collect when you use the GovAI website and apps, how we use it, where we keep it and the choices you have.`,
      ],
    },
    {
      id: 'information-we-collect',
      heading: 'Information we collect',
      items: [
        'Account details: your full name as shown on your NIC, NIC number, mobile number and email address.',
        'Your password: entered only into our secure sign-in system (Keycloak), which stores it as a one-way hash. We cannot see or recover your password.',
        'Profile details you choose to add: your name in Sinhala and Tamil, date of birth, gender, address and profile photo.',
        'Conversations: the questions you ask GovAI, the answers you receive and the context GovAI keeps to continue a conversation.',
        'Notifications: account messages we send you, such as email verification and password change notices, and your notification settings.',
        'Security information: sign-in sessions, timestamps and limited technical details, such as your network address, used to keep accounts safe and prevent abuse.',
      ],
    },
    {
      id: 'how-we-use',
      heading: 'How we use your information',
      items: [
        'To create and secure your account, verify your email address and let you sign in.',
        'To answer your questions about government services and continue your conversations.',
        'To send account emails and notifications you need, such as verification and password reset messages.',
        'To protect GovAI and its users, including detecting misuse and limiting repeated failed sign-in attempts.',
        'To maintain and improve the reliability and quality of the service.',
      ],
      note: 'We do not sell your information, show advertising, or use your information for marketing.',
    },
    {
      id: 'protection',
      heading: 'How we protect your information',
      items: [
        'Secure sign-in: accounts are managed by Keycloak, an established identity and access management system.',
        'Encrypted connections: all traffic between your device and GovAI uses HTTPS.',
        'Encryption at rest: conversations, conversation memory and sensitive profile details are stored encrypted, and identifiers such as NIC numbers are protected with keyed hashing.',
        'Separation: accounts, conversations and notifications are kept in separate databases, and each part of GovAI can reach only the data it needs.',
        'Secure sessions: your sign-in cookie cannot be read by scripts on the page and is sent only over encrypted connections to GovAI.',
      ],
    },
    {
      id: 'storage',
      heading: 'Where your information is stored',
      paragraphs: [
        'Your account, profile, profile photo, conversations and notifications are stored on servers operated by the Faculty of Engineering, University of Ruhuna, Sri Lanka. We do not store them with outside hosting or cloud storage providers.',
      ],
    },
    {
      id: 'ai-processing',
      heading: 'AI processing of your questions',
      paragraphs: [
        'To write an answer, GovAI sends the text of your question, a short summary of the conversation so far and the relevant government service information to Microsoft Azure OpenAI Service. This is the only outside service that receives the content of your conversations.',
      ],
      items: [
        'Your name, NIC number, mobile number, email address and account identifiers are never sent with your question.',
        'Email addresses and long numbers, such as NIC and phone numbers, are removed from the conversation summary and search requests before they leave our servers.',
        'Under Microsoft’s Azure OpenAI terms, the information we send is not used to train Microsoft’s or OpenAI’s models.',
      ],
      note: 'Your question is sent as you write it, so please do not include personal details such as NIC numbers, phone numbers or addresses in your questions.',
    },
    {
      id: 'sharing',
      heading: 'When we share information',
      paragraphs: ['We share personal information only:'],
      items: [
        'with Microsoft Azure OpenAI Service, as described above, to write answers to your questions;',
        'to deliver emails you need, such as verification and password reset messages, to the address you gave us;',
        'when the law requires it, or to protect the safety and security of GovAI and its users.',
      ],
    },
    {
      id: 'retention',
      heading: 'How long we keep information',
      paragraphs: [
        'We keep your account, profile and conversations while your account is active. When you ask us to delete your account, we delete or anonymise your personal information, except where we must keep limited records for security or legal reasons. Security records are kept only as long as needed for that purpose.',
      ],
    },
    {
      id: 'your-rights',
      heading: 'Your choices and rights',
      items: [
        'View and update your profile details at any time from your Personal information page.',
        'Ask us for a copy of your personal information, or to correct or delete it.',
        'Ask us to close your account.',
        'Raise a concern with us at any time using the details below.',
      ],
      note: 'We handle requests in line with Sri Lanka’s Personal Data Protection Act, No. 9 of 2022.',
    },
    {
      id: 'children',
      heading: 'Children',
      paragraphs: [
        'GovAI is intended for adults who hold a Sri Lankan National Identity Card. We do not knowingly collect information from children.',
      ],
    },
    {
      id: 'changes',
      heading: 'Changes to this policy',
      paragraphs: [
        'We may update this policy as GovAI changes. The date at the top shows when it was last updated. If a change significantly affects how we use your information, we will tell you in GovAI before it takes effect.',
      ],
    },
    contactSection('this policy or your privacy'),
  ],
}
