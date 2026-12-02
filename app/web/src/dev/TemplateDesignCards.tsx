import type { ReactNode } from 'react'
// Static JSX fixtures adapted from the desktop samples reviewed by the user.
// These are DEV-only visual examples, never service payloads or action handlers.
// Verification badges, contacts and source labels are illustrative design text.
function T01Design() {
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

function T02Design() {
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

function T03Design() {
  return <>
    <section className="bubble">
      <p className="intro">
        {"These IRD regional offices register TINs and hand out TIN Certificates:"}
      </p>
      <div className="location-banner">
        <PreviewLocateIcon />
        <div>
          <strong>
            {"Sort by distance?"}
          </strong>
          <p>
            {"Uses your location once. Not saved."}
          </p>
        </div>
        <PreviewAction className="action outline" label="Use location">
          {"Use location"}
        </PreviewAction>
      </div>
      <article className="display-card office">
        <div className="office-title">
          <h2>
            {"IRD Galle Regional Office"}
          </h2>
          <span className="badge good">
            <PreviewVerifiedIcon />
            {"Verified pin"}
          </span>
        </div>
        <p className="address">
          {"No. 7/4, Wakwella Road, Galle"}
        </p>
        <div className="office-bottom">
          <span className="office-phone">
            <PreviewPhoneIcon />
            {"091 222 2504"}
          </span>
          <div className="row-actions">
            <PreviewCallButton />
            <PreviewDirectionsButton />
          </div>
        </div>
        <p className="small-source">
          {"ⓘ  Handbook v3.0 · p. 17"}
        </p>
      </article>
      <article className="display-card office">
        <div className="office-title">
          <h2>
            {"IRD Matara Regional Office"}
          </h2>
          <PreviewAddressBadge />
        </div>
        <p className="address">
          {"No. 15, Gunawardana Mawatha, Pallimulla, Matara"}
        </p>
        <div className="office-bottom">
          <span className="office-phone">
            <PreviewPhoneIcon />
            {"041 222 2933"}
          </span>
          <PreviewRegionalDirections />
        </div>
        <p className="small-source">
          {"ⓘ  Handbook v3.0 · p. 17"}
        </p>
      </article>
      <article className="display-card office">
        <div className="office-title">
          <h2>
            {"IRD Kalutara Regional Office"}
          </h2>
          <PreviewAddressBadge />
        </div>
        <p className="address">
          {"No. 195/4, Galle Road, Kalutara"}
        </p>
        <div className="office-bottom">
          <span className="office-phone">
            <PreviewPhoneIcon />
            {"034 222 2216"}
          </span>
          <PreviewRegionalDirections />
        </div>
        <p className="small-source">
          {"ⓘ  Handbook v3.0 · p. 17"}
        </p>
      </article>
      <PreviewAction className="action secondary show-all" label="Show all 15 regional offices">
        <PreviewLineIcon>
          <path d="m9 5 7 7-7 7">
          </path>
        </PreviewLineIcon>
        {"Show all 15 regional offices"}
      </PreviewAction>
    </section>
  </>
}

function T04Design() {
  return <>
    <section className="bubble">
      <p className="intro">
        {"Call the IRD Call Centre, or contact the Primary Registration Unit directly."}
      </p>
      <article className="display-card">
        <div className="card-heading">
          <div className="symbol ">
            <PreviewPhoneIcon />
          </div>
          <div>
            <h2>
              {"Inland Revenue Department"}
            </h2>
            <p>
              {"TIN registration contacts"}
            </p>
          </div>
        </div>
        <div className="contact-row">
          <PreviewPhoneIcon />
          <div className="contact-value">
            {"1944"}
            <small>
              {"Call Centre · Mon–Fri 9 am–7 pm, Sat 9 am–1 pm"}
            </small>
          </div>
          <PreviewPhoneActions />
        </div>
        <PreviewRegistrationPhone />
        <div className="contact-row">
          <PreviewMailIcon />
          <div className="contact-value">
            {"pr@ird.gov.lk"}
            <small>
              {"Primary Registration Unit"}
            </small>
          </div>
          <PreviewEmailActions />
        </div>
        <div className="contact-row">
          <PreviewPhoneIcon />
          <div className="contact-value">
            {"+94 11 213 5135"}
            <small>
              {"From abroad · general line"}
            </small>
          </div>
          <PreviewPhoneActions />
        </div>
        <div className="note-box">
          <PreviewGlobeIcon />
          <span>
            {"Buttons open your phone or mail app. GovAI doesn’t call or email for you."}
          </span>
        </div>
      </article>
      <div className="source">
        <span className="info">
          {"i"}
        </span>
        <span>
          {"Source: IRD TIN Registration Handbook v3.0 · pp. 14–17 · reviewed 14 Nov 2026"}
        </span>
      </div>
    </section>
    <div className="next">
      {"Ask next"}
    </div>
    <div className="chips">
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"Office opening hours"}
      </button>
      <button disabled>
        <img src="/assets/figma/shell/message.svg" alt="" />
        {"Find an IRD office"}
      </button>
    </div>
  </>
}

function T05Design() {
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

function T06Design() {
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

function T07Design() {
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

function T08Design() {
  return <>
    <div className="state-board">
      <section className="state">
        <h2>
          {"A · NOT VERIFIED → PLAIN TEXT, NO BUTTONS"}
        </h2>
        <div className="display-card">
          <div className="card-heading">
            <PreviewOfficeSymbol />
            <div>
              <h2>
                {"IRD Badulla Regional Office"}
              </h2>
              <p>
                {"No. 17, Udayaraja Mawatha, Badulla"}
              </p>
            </div>
          </div>
          <p className="plain-phone">
            <PreviewPhoneIcon />
            {"  055 222 2490"}
          </p>
          <div className="note-box warning">
            <PreviewLineIcon>
              <path d="m12 2 11 20H1Z">
              </path>
              <path d="M12 8v6m0 3v1">
              </path>
            </PreviewLineIcon>
            <span>
              {"This contact hasn’t been verified yet, so GovAI shows it as text only. Please confirm with the office."}
            </span>
          </div>
        </div>
      </section>
      <section className="state">
        <h2>
          {"B · MAP COULDN’T LOAD"}
        </h2>
        <div className="display-card">
          <div className="map-unavailable">
            <PreviewMapUnavailableIcon />
            <span>
              {"Map isn’t available right now"}
            </span>
          </div>
          <h2>
            {"IRD Head Office – Primary Registration Unit"}
          </h2>
          <p className="address">
            {"Sir Chittampalam A. Gardiner Mawatha, Colombo 02"}
          </p>
          <div className="button-row">
            <PreviewSearchMapsButton />
            <PreviewCopyAddressButton />
          </div>
        </div>
      </section>
      <section className="state">
        <h2>
          {"C · LOCATION PERMISSION (OPTIONAL)"}
        </h2>
        <div className="permission">
          <div className="symbol">
            <PreviewLocateIcon />
          </div>
          <h3>
            {"Use your location once?"}
          </h3>
          <p>
            {"GovAI will sort offices by distance. Your location isn’t saved to your chats. You can still search by town."}
          </p>
          <div className="button-row">
            <PreviewAction className="action primary" label="Allow once">
              {"Allow once"}
            </PreviewAction>
            <PreviewAction className="action secondary" label="Not now">
              {"Not now"}
            </PreviewAction>
          </div>
        </div>
      </section>
      <section className="state">
        <h2>
          {"D · UNSAFE OR UNAPPROVED LINK BLOCKED"}
        </h2>
        <div className="display-card">
          <div className="card-heading">
            <div className="symbol ">
              <PreviewMapUnavailableIcon />
            </div>
            <div>
              <h2>
                {"Link not available"}
              </h2>
              <p>
                {"This link isn’t on GovAI’s approved list of official sites."}
              </p>
            </div>
          </div>
          <div className="note-box danger">
            <PreviewVerifiedIcon />
            <span>
              {"GovAI won’t open it. Find the service on the department’s official website instead."}
            </span>
          </div>
        </div>
      </section>
      <section className="state">
        <h2>
          {"E · CARD LOADING"}
        </h2>
        <div className="display-card">
          <div className="skeleton-head">
            <div className="skeleton skeleton-icon">
            </div>
            <div className="skeleton-lines">
              <div className="skeleton skeleton-line">
              </div>
              <div className="skeleton skeleton-line short">
              </div>
            </div>
          </div>
          <div className="skeleton skeleton-map">
          </div>
          <div className="skeleton-buttons">
            <div className="skeleton">
            </div>
            <div className="skeleton">
            </div>
          </div>
        </div>
      </section>
      <section className="state">
        <h2>
          {"F · COPIED (TOAST)"}
        </h2>
        <div className="toast-sample">
          <PreviewLineIcon>
            <circle cx="12" cy="12" r="10">
            </circle>
            <path d="m7 12 3 3 7-7">
            </path>
          </PreviewLineIcon>
          {"Phone number copied"}
        </div>
        <p className="toast-explanation">
          {"Shown for 2 seconds after any Copy button."}
          <br />
          {"Screen readers announce the same text."}
        </p>
      </section>
    </div>
  </>
}

const designs = [T01Design, T02Design, T03Design, T04Design, T05Design, T06Design, T07Design, T08Design]
export function TemplateDesignCards({ index }: { index: number }) {
  const Design = designs[index] ?? T01Design
  return <Design />
}

// Reusable static preview pieces. All actions remain disabled.
function PreviewRegistrationSteps() {
  return <div className="steps">
        <div className="step">
          <span className="number">
            {"1"}
          </span>
          <div>
            <h2>
              {"Get your details ready"}
            </h2>
            <p>
              {"Your NIC scanned as one PDF (both sides), plus an email address and mobile number."}
            </p>
          </div>
        </div>
        <div className="step">
          <span className="number">
            {"2"}
          </span>
          <div>
            <h2>
              {"Open Taxpayer Registration"}
            </h2>
            <p>
              {"On the IRD e-Services website, choose Taxpayer Registration."}
            </p>
          </div>
        </div>
        <div className="step">
          <span className="number">
            {"3"}
          </span>
          <div>
            <h2>
              {"Fill in the form and upload"}
            </h2>
            <p>
              {"Enter your personal details and upload the NIC PDF."}
            </p>
          </div>
        </div>
        <div className="step">
          <span className="number">
            {"4"}
          </span>
          <div>
            <h2>
              {"Submit and save the number"}
            </h2>
            <p>
              {"Keep the acknowledgement number. You’ll need it if you follow up."}
            </p>
          </div>
        </div>
      </div>;
}

function PreviewVerifiedIcon() {
  return <PreviewLineIcon>
                <path d="m12 2 9 4v6c0 6-9 10-9 10S3 18 3 12V6Z">
                </path>
                <path d="m8 12 3 3 5-6">
                </path>
              </PreviewLineIcon>;
}

function PreviewOfficeSymbol() {
  return <div className="symbol ">
              <PreviewOfficeIcon />
            </div>;
}

function PreviewOfficeIcon() {
  return <PreviewLineIcon>
                <rect x="5" y="3" width="14" height="19" rx="2">
                </rect>
                <path d="M9 7h2m2 0h2M9 11h2m2 0h2M10 22v-6h4v6M5 9H2v13h20V9h-3">
                </path>
              </PreviewLineIcon>;
}

function PreviewDirectionsButton() {
  return <PreviewAction className="action primary" label="Directions">
              <PreviewLineIcon>
                <path d="m22 2-7 20-4-9-9-4Z">
                </path>
                <path d="m11 13 11-11">
                </path>
              </PreviewLineIcon>
              {"Directions"}
            </PreviewAction>;
}

function PreviewCopyAddressButton() {
  return <PreviewAction className="action secondary" label="Copy address">
              <PreviewCopyIcon />
              {"Copy address"}
            </PreviewAction>;
}

function PreviewCopyIcon() {
  return <PreviewLineIcon>
                <rect x="8" y="8" width="13" height="14" rx="2">
                </rect>
                <path d="M16 8V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4">
                </path>
              </PreviewLineIcon>;
}

function PreviewRegistrationPhone() {
  return <div className="contact-row">
            <PreviewPhoneIcon />
            <div className="contact-value">
              {"011 213 4203"}
              <small>
                {"Primary Registration Unit"}
              </small>
            </div>
            <PreviewPhoneActions />
          </div>;
}

function PreviewPhoneIcon() {
  return <PreviewLineIcon>
              <path d="M22 16.9V20a2 2 0 0 1-2.2 2A19.8 19.8 0 0 1 2 4.2 2 2 0 0 1 4 2h3.1a2 2 0 0 1 2 1.7l.5 3a2 2 0 0 1-.6 1.7L7.7 9.7a16 16 0 0 0 6.6 6.6l1.3-1.3a2 2 0 0 1 1.7-.6l3 .5a2 2 0 0 1 1.7 2Z">
              </path>
            </PreviewLineIcon>;
}

function PreviewPhoneActions() {
  return <div className="row-actions">
              <PreviewCopyButton />
              <PreviewCallButton />
            </div>;
}

function PreviewCopyButton() {
  return <PreviewAction className="action secondary square" label="Copy">
                <PreviewCopyIcon />
              </PreviewAction>;
}

function PreviewCallButton() {
  return <PreviewAction className="action tinted square" label="Call">
                <PreviewPhoneIcon />
              </PreviewAction>;
}

function PreviewRegistrationEmail() {
  return <div className="contact-row">
            <PreviewMailIcon />
            <div className="contact-value">
              {"pr@ird.gov.lk"}
            </div>
            <PreviewEmailActions />
          </div>;
}

function PreviewMailIcon() {
  return <PreviewLineIcon>
              <rect x="2" y="4" width="20" height="16" rx="2">
              </rect>
              <path d="m2 5 10 8L22 5">
              </path>
            </PreviewLineIcon>;
}

function PreviewEmailActions() {
  return <div className="row-actions">
              <PreviewCopyButton />
              <PreviewEmailButton />
            </div>;
}

function PreviewEmailButton() {
  return <PreviewAction className="action tinted square" label="Email">
                <PreviewMailIcon />
              </PreviewAction>;
}

function PreviewLocateIcon() {
  return <PreviewLineIcon>
          <circle cx="12" cy="12" r="8">
          </circle>
          <circle cx="12" cy="12" r="3">
          </circle>
          <path d="M12 1v3m0 16v3M1 12h3m16 0h3">
          </path>
        </PreviewLineIcon>;
}

function PreviewAddressBadge() {
  return <span className="badge ">
            <PreviewLocationIcon />
            {"Address only"}
          </span>;
}

function PreviewLocationIcon() {
  return <PreviewLineIcon>
              <path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z">
              </path>
              <circle cx="12" cy="10" r="2.5">
              </circle>
            </PreviewLineIcon>;
}

function PreviewRegionalDirections() {
  return <div className="row-actions">
            <PreviewCallButton />
            <PreviewSearchMapsButton />
          </div>;
}

function PreviewSearchMapsButton() {
  return <PreviewAction className="action secondary" label="Search in Maps">
              <PreviewLocationIcon />
              {"Search in Maps"}
            </PreviewAction>;
}

function PreviewGlobeIcon() {
  return <PreviewLineIcon>
            <path d="M14 3h7v7m0-7L10 14M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5">
            </path>
          </PreviewLineIcon>;
}

function PreviewWebsiteSymbol() {
  return <div className="symbol green">
            <PreviewWebsiteIcon />
          </div>;
}

function PreviewWebsiteIcon() {
  return <PreviewLineIcon>
              <circle cx="12" cy="12" r="10">
              </circle>
              <ellipse cx="12" cy="12" rx="4" ry="10">
              </ellipse>
              <path d="M2 12h20">
              </path>
            </PreviewLineIcon>;
}

function PreviewLockIcon() {
  return <PreviewLineIcon>
            <rect x="4" y="10" width="16" height="12" rx="2">
            </rect>
            <path d="M7 10V7a5 5 0 0 1 10 0v3">
            </path>
          </PreviewLineIcon>;
}

function PreviewOfficialBadge() {
  return <span className="badge good">
            <PreviewVerifiedIcon />
            {"gov.lk"}
          </span>;
}

function PreviewDocumentSymbol() {
  return <div className="symbol ">
            <PreviewDocumentIcon />
          </div>;
}

function PreviewDocumentIcon() {
  return <PreviewLineIcon>
              <path d="M14 2H5a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V9Z">
              </path>
              <path d="M14 2v7h7M7 13h10M7 17h10M7 8h2">
              </path>
            </PreviewLineIcon>;
}

function PreviewDocumentActions() {
  return <div className="button-row">
          <PreviewViewButton />
          <PreviewDownloadButton />
        </div>;
}

function PreviewViewButton() {
  return <PreviewAction className="action secondary" label="View">
            <PreviewViewIcon />
            {"View"}
          </PreviewAction>;
}

function PreviewViewIcon() {
  return <PreviewLineIcon>
              <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8S1 12 1 12Z">
              </path>
              <circle cx="12" cy="12" r="3">
              </circle>
            </PreviewLineIcon>;
}

function PreviewDownloadButton() {
  return <PreviewAction className="action outline" label="Download">
            <PreviewLineIcon>
              <path d="M12 2v13m-5-5 5 5 5-5M3 15v6h18v-6">
              </path>
            </PreviewLineIcon>
            {"Download"}
          </PreviewAction>;
}

function PreviewMapUnavailableIcon() {
  return <PreviewLineIcon>
              <path d="m3 3 18 18M8 8l-2 2a5 5 0 0 0 7 7l2-2M10 7l2-2a5 5 0 0 1 7 7l-2 2">
              </path>
            </PreviewLineIcon>;
}

function PreviewLineIcon({ children }: { children: ReactNode }) {
  return <svg className="line-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{children}</svg>;
}

function PreviewAction({ className, label, children }: { className: string; label: string; children: ReactNode }) {
  return <button type="button" className={className} disabled aria-label={label + ' — visual preview'} title="Visual sample only">{children}</button>;
}
