import { useState } from 'react'
import { Brand } from '../components/Brand'
import { Icon } from '../components/Icon'
import { Sidebar } from '../components/layout/Sidebar'
import { TemplateDesignCards } from './TemplateDesignCards'
import { templateExamples } from './templatePreviewData'
import '../styles/application.css'
import '../styles/messageTemplates.css'
import './templateDesignCards.css'
import './templateGallery.css'

// Isolated development route: no authentication mounting or agent requests.
export default function TemplateGallery() {
  const [index, setIndex] = useState(0)
  const example = templateExamples[index] ?? templateExamples[0]
  function choose(next: number) {
    setIndex(Math.max(0, Math.min(templateExamples.length - 1, next)))
  }
  return <div className="application-layout template-gallery">
    <header className="application-header">
      <div className="header-brand"><Brand showSubtitle={false} emblem="/assets/figma/shell/emblem.png" /><span className="brand-divider" /><p className="brand-slogan">Smarter government.<br />Brighter Sri Lanka.</p></div>
      <div className="header-account">
        <span className="shell-language"><Icon collection="shell" name="globe" />English<Icon collection="shell" name="chevron" /></span>
        <Icon collection="shell" name="notifications" />
        <span className="user-avatar">SC</span><span className="template-account"><strong>Citizen</strong><small>GovAI Plus</small></span><Icon collection="shell" name="user-chevron" />
      </div>
    </header>
    <div className="application-body">
      <div className="desktop-sidebar" onClick={event => { if ((event.target as HTMLElement).closest('a')) event.preventDefault() }}>
        <Sidebar preview onLogout={() => {}} page="chat" onNewChat={() => choose(0)} />
      </div>
      <main className="template-gallery-main">
        <header className="template-gallery-toolbar">
          <div><h1>{example.title}</h1><p><span />GovAI assistant</p></div>
          <nav className="template-gallery-picker" aria-label="Template review">
            <button type="button" aria-label="Previous template" disabled={index === 0} onClick={() => choose(index - 1)}>‹</button>
            <label><span className="sr-only">Choose a template</span><select aria-label="Choose a template" value={index} onChange={event => choose(Number(event.target.value))}>{templateExamples.map((item, i) => <option key={item.id} value={i}>{item.id}</option>)}</select></label>
            <span className="template-gallery-count">{index + 1}/8</span>
            <button type="button" aria-label="Next template" disabled={index === 7} onClick={() => choose(index + 1)}>›</button>
          </nav>
        </header>
        <div className="template-gallery-scroll" key={example.id} tabIndex={0} role="region" aria-label={`${example.id} design preview`}>
          <div className={`template-gallery-conversation ${example.id === 'T08' ? 'state-content' : ''}`}>
            {example.id === 'T08' ? <><h2 className="template-state-title">T08 · Fallback, privacy and system states</h2><p className="state-intro">Desktop component variants · Each panel shows a separate state.</p></> : <>
              <div className="today">Today</div><div className="question">{example.question}</div><div className="time">9:40 AM &nbsp; ✓✓</div>
              <div className="sender"><div className="avatar"><img src="/assets/figma/shell/assistant-avatar.png" alt="" /></div><strong>GovAI</strong><small>9:41 AM</small></div>
            </>}
            <TemplateDesignCards index={index} />
            {example.id !== 'T08' && <div className="composer-wrap"><div className="composer">
              <button className="plus" type="button" disabled aria-label="Attachments unavailable in preview"><Icon collection="shell" name="plus" /></button>
              <span className="placeholder">Ask a follow-up question</span><Icon collection="shell" name="mic" />
              <button className="send" type="button" disabled aria-label="Sending unavailable in preview"><Icon collection="shell" name="send" /></button>
            </div></div>}
            <p className="review-note">{example.id} · Visual sample only · Wording, source labels and verification badges reproduce the supplied design; not independently verified.<br />Maps and actions are illustrative. No location, contact, website or document integration is connected.</p>
          </div>
        </div>
      </main>
    </div>
  </div>
}
