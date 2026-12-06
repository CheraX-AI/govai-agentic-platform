import { PreviewRegistrationSteps, PreviewOfficeSymbol, PreviewPhoneIcon, PreviewPhoneActions, PreviewRegistrationEmail, PreviewSearchMapsButton, PreviewGlobeIcon, PreviewDocumentSymbol, PreviewDocumentActions, PreviewAction } from '../shared/TemplatePreviewParts'

// Reviewed visual template. Sample evidence and disabled actions are illustrative.
export function T07CombinedServiceTemplate() {
  return <>
    <section className="bubble">
      <p className="intro">
        {"A TIN is a nine-digit number from the IRD. Registration is free and is generally required for resident individuals aged 18 or older."}
      </p>
      <div className="combined">
        <PreviewRegistrationSteps />
        <div className="button-row">
          <PreviewAction className="action primary" label="Register on IRD e-Services">
            <PreviewGlobeIcon />
            {"Register on IRD e-Services"}
          </PreviewAction>
        </div>
        <div className="combined-grid">
          <article className="display-card">
            <div className="card-heading">
              <PreviewDocumentSymbol />
              <div>
                <h2>
                  {"Individual TIN Registration Form"}
                </h2>
                <p>
                  {"TPR_002_E-R2.0 · PDF · English"}
                </p>
              </div>
            </div>
            <PreviewDocumentActions />
          </article>
          <article className="display-card">
            <div className="card-heading">
              <PreviewOfficeSymbol />
              <div>
                <h2>
                  {"IRD Head Office – Registration Unit"}
                </h2>
                <p>
                  {"Sir Chittampalam A. Gardiner Mawatha, Colombo 02"}
                </p>
              </div>
            </div>
            <div className="button-row">
              <PreviewSearchMapsButton />
            </div>
            <div className="contact-row">
              <PreviewPhoneIcon />
              <div className="contact-value">
                {"011 213 4203"}
              </div>
              <PreviewPhoneActions />
            </div>
            <PreviewRegistrationEmail />
          </article>
        </div>
      </div>
      <div className="source">
        <span className="info">
          {"i"}
        </span>
        <span>
          {"Source: IRD TIN Registration Handbook v3.0 · pp. 6–8, 14–15 · reviewed 14 Nov 2026"}
        </span>
      </div>
    </section>
  </>
}
