import { PreviewRegistrationSteps } from '../shared/TemplatePreviewParts'

// Reviewed visual template. Sample evidence and disabled actions are illustrative.
export function T01StepByStepTemplate() {
  return <>
    <section className="bubble">
      <p className="intro">
        {"You can register online in about 4 steps. It’s free."}
      </p>
      <div className="tags">
        <span className="tag">
          <svg viewBox="0 0 24 24" fill="none" stroke="#006b49" strokeWidth="1.8">
            <rect x="3" y="5" width="18" height="15" rx="3">
            </rect>
            <path d="M3 9h18M17 13h4">
            </path>
          </svg>
          {"Free"}
        </span>
        <span className="tag">
          <svg viewBox="0 0 24 24" fill="none" stroke="#666" strokeWidth="1.8">
            <rect x="2" y="3" width="13" height="11" rx="2">
            </rect>
            <rect x="16" y="10" width="6" height="11" rx="1">
            </rect>
            <path d="M6 18h7M9 14v4">
            </path>
          </svg>
          {"Online or in person"}
        </span>
        <span className="tag">
          <svg viewBox="0 0 24 24" fill="none" stroke="#666" strokeWidth="1.8">
            <circle cx="12" cy="7" r="4">
            </circle>
            <path d="M4 22v-3a8 8 0 0 1 16 0v3">
            </path>
          </svg>
          {"Residents 18+"}
        </span>
      </div>
      <PreviewRegistrationSteps />
      <div className="source">
        <span className="info">
          {"i"}
        </span>
        <span>
          {"Source: IRD TIN Registration Handbook v3.0 · pp. 6–8 · reviewed 14 Nov 2026"}
        </span>
      </div>
    </section>
    <div className="next">
      {"Ask next"}
    </div>
    <div className="chips">
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"Open IRD e-Services"}
      </button>
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"Register in person instead"}
      </button>
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"Download the TIN form"}
      </button>
    </div>
  </>
}
