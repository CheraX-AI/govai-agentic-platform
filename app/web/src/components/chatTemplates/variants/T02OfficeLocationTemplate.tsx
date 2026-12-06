import { PreviewVerifiedIcon, PreviewOfficeSymbol, PreviewDirectionsButton, PreviewCopyAddressButton, PreviewRegistrationPhone, PreviewRegistrationEmail, PreviewLineIcon } from '../shared/TemplatePreviewParts'

// Reviewed visual template. Sample evidence and disabled actions are illustrative.
export function T02OfficeLocationTemplate() {
  return <>
    <section className="bubble">
      <p className="intro">
        {"Go to the Primary Registration Unit, 2nd floor, IRD Head Office in Colombo 02."}
      </p>
      <article className="display-card map-card">
        <div className="map-art" aria-label="Illustrative map only; not a real location">
          <svg viewBox="0 0 810 220" preserveAspectRatio="none" aria-hidden="true">
            <rect width="810" height="220" fill="#eef2ee">
            </rect>
            <rect x="18" y="60" width="145" height="57" rx="10" fill="#e3e7eb">
            </rect>
            <rect x="664" y="37" width="118" height="64" rx="12" fill="#e3e7eb">
            </rect>
            <rect x="405" y="149" width="136" height="55" rx="12" fill="#d7eada">
            </rect>
            <path d="M0 46 810 32M235 0l61 220M574 0q-10 114 94 220M0 135q430 24 810-20M0 197l810 13" fill="none" stroke="white" strokeWidth="13">
            </path>
            <ellipse cx="409" cy="131" rx="17" ry="5" fill="#ccd2ce">
            </ellipse>
            <path d="M409 131s-28-28-28-48a28 28 0 0 1 56 0c0 20-28 48-28 48Z" fill="#a30f2d">
            </path>
            <circle cx="409" cy="82" r="10" fill="white">
            </circle>
          </svg>
          <span className="map-badge">
            <span className="badge good">
              <PreviewVerifiedIcon />
              {"Verified location"}
            </span>
          </span>
          <span className="map-caption">
            {"Illustrative map · Design sample"}
          </span>
        </div>
        <div className="map-details">
          <div className="card-heading">
            <PreviewOfficeSymbol />
            <div>
              <h2>
                {"IRD Head Office – Primary Registration Unit"}
              </h2>
              <p>
                {"2nd Floor, Sir Chittampalam A. Gardiner Mawatha, Colombo 02"}
              </p>
            </div>
          </div>
          <p className="hours">
            <PreviewLineIcon>
              <circle cx="12" cy="12" r="10">
              </circle>
              <path d="M12 6v6l4 2">
              </path>
            </PreviewLineIcon>
            {"Mon–Fri, 8.30 am – 4.15 pm · closed on public holidays"}
          </p>
          <div className="button-row">
            <PreviewDirectionsButton />
            <PreviewCopyAddressButton />
          </div>
          <PreviewRegistrationPhone />
          <PreviewRegistrationEmail />
        </div>
      </article>
      <div className="source">
        <span className="info">
          {"i"}
        </span>
        <span>
          {"Source: IRD TIN Registration Handbook v3.0 · pp. 14–15 · reviewed 14 Nov 2026"}
        </span>
      </div>
    </section>
    <div className="next">
      {"Ask next"}
    </div>
    <div className="chips">
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"Other IRD offices"}
      </button>
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"What should I bring?"}
      </button>
    </div>
  </>
}
