import { PreviewCopyButton, PreviewGlobeIcon, PreviewWebsiteSymbol, PreviewLockIcon, PreviewOfficialBadge, PreviewAction } from '../shared/TemplatePreviewParts'

// Reviewed visual template. Sample evidence and disabled actions are illustrative.
export function T05OfficialWebsiteTemplate() {
  return <>
    <section className="bubble">
      <p className="intro">
        {"Register on the IRD’s official e-Services site. It works from anywhere, including abroad."}
      </p>
      <article className="display-card">
        <div className="card-heading">
          <PreviewWebsiteSymbol />
          <div>
            <h2>
              {"IRD e-Services – Taxpayer Registration"}
            </h2>
            <p>
              {"Register for a TIN online"}
            </p>
          </div>
        </div>
        <div className="domain">
          <PreviewLockIcon />
          <span>
            {"eservices.ird.gov.lk"}
          </span>
          <PreviewOfficialBadge />
        </div>
        <div className="button-row">
          <PreviewAction className="action primary" label="Open official site">
            <PreviewGlobeIcon />
            {"Open official site"}
          </PreviewAction>
          <PreviewCopyButton />
        </div>
      </article>
      <article className="display-card">
        <div className="card-heading">
          <PreviewWebsiteSymbol />
          <div>
            <h2>
              {"Inland Revenue Department"}
            </h2>
            <p>
              {"Official website · forms and notices"}
            </p>
          </div>
        </div>
        <div className="domain">
          <PreviewLockIcon />
          <span>
            {"www.ird.gov.lk"}
          </span>
          <PreviewOfficialBadge />
        </div>
        <div className="button-row">
          <PreviewAction className="action secondary" label="Open official site">
            <PreviewGlobeIcon />
            {"Open official site"}
          </PreviewAction>
          <PreviewCopyButton />
        </div>
      </article>
      <div className="source">
        <span className="info">
          {"i"}
        </span>
        <span>
          {"Source: IRD TIN Registration Handbook v3.0 · p. 14, s. 15.2 · links recorded 13 Nov 2026"}
        </span>
      </div>
    </section>
    <div className="next">
      {"Ask next"}
    </div>
    <div className="chips">
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"What do I need before I start?"}
      </button>
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"Check if I already have a TIN"}
      </button>
    </div>
  </>
}
