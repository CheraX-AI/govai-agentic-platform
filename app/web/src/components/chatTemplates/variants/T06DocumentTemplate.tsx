import { PreviewVerifiedIcon, PreviewLocationIcon, PreviewDocumentSymbol, PreviewDocumentActions } from '../shared/TemplatePreviewParts'

// Reviewed visual template. Sample evidence and disabled actions are illustrative.
export function T06DocumentTemplate() {
  return <>
    <section className="bubble">
      <p className="intro">
        {"Use form TPR_002_E. The form and the service are free."}
      </p>
      <article className="display-card">
        <div className="card-heading">
          <PreviewDocumentSymbol />
          <div>
            <h2>
              {"Individual TIN Registration Form"}
            </h2>
            <p>
              {"TPR_002_E-R2.0"}
            </p>
          </div>
        </div>
        <div className="doc-tags">
          <span className="badge ">
            {"PDF"}
          </span>
          <span className="badge ">
            {"English only"}
          </span>
          <span className="badge good">
            <PreviewVerifiedIcon />
            {"Official"}
          </span>
        </div>
        <p className="hours">
          <PreviewLocationIcon />
          {"Hand in at the Primary Registration Unit, or any Metro or Regional office"}
        </p>
        <PreviewDocumentActions />
      </article>
      <article className="display-card">
        <div className="card-heading">
          <PreviewDocumentSymbol />
          <div>
            <h2>
              {"Change of details – Individual"}
            </h2>
            <p>
              {"TPR_009_E"}
            </p>
          </div>
        </div>
        <div className="doc-tags">
          <span className="badge ">
            {"PDF"}
          </span>
          <span className="badge ">
            {"English only"}
          </span>
        </div>
        <PreviewDocumentActions />
      </article>
      <div className="source">
        <span className="info">
          {"i"}
        </span>
        <span>
          {"Source: IRD TIN Registration Handbook v3.0 · pp. 7, 18 · links recorded 13 Nov 2026"}
        </span>
      </div>
    </section>
    <div className="next">
      {"Ask next"}
    </div>
    <div className="chips">
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"Where do I hand this in?"}
      </button>
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"Register online instead"}
      </button>
    </div>
  </>
}
