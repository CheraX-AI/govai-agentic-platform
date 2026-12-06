import type { ReactNode } from 'react'
// Shared display-only pieces. No live records or external action handlers.
export function PreviewRegistrationSteps() {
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

export function PreviewVerifiedIcon() {
  return <PreviewLineIcon>
                <path d="m12 2 9 4v6c0 6-9 10-9 10S3 18 3 12V6Z">
                </path>
                <path d="m8 12 3 3 5-6">
                </path>
              </PreviewLineIcon>;
}

export function PreviewOfficeSymbol() {
  return <div className="symbol ">
              <PreviewOfficeIcon />
            </div>;
}

export function PreviewOfficeIcon() {
  return <PreviewLineIcon>
                <rect x="5" y="3" width="14" height="19" rx="2">
                </rect>
                <path d="M9 7h2m2 0h2M9 11h2m2 0h2M10 22v-6h4v6M5 9H2v13h20V9h-3">
                </path>
              </PreviewLineIcon>;
}

export function PreviewDirectionsButton() {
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

export function PreviewCopyAddressButton() {
  return <PreviewAction className="action secondary" label="Copy address">
              <PreviewCopyIcon />
              {"Copy address"}
            </PreviewAction>;
}

export function PreviewCopyIcon() {
  return <PreviewLineIcon>
                <rect x="8" y="8" width="13" height="14" rx="2">
                </rect>
                <path d="M16 8V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4">
                </path>
              </PreviewLineIcon>;
}

export function PreviewRegistrationPhone() {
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

export function PreviewPhoneIcon() {
  return <PreviewLineIcon>
              <path d="M22 16.9V20a2 2 0 0 1-2.2 2A19.8 19.8 0 0 1 2 4.2 2 2 0 0 1 4 2h3.1a2 2 0 0 1 2 1.7l.5 3a2 2 0 0 1-.6 1.7L7.7 9.7a16 16 0 0 0 6.6 6.6l1.3-1.3a2 2 0 0 1 1.7-.6l3 .5a2 2 0 0 1 1.7 2Z">
              </path>
            </PreviewLineIcon>;
}

export function PreviewPhoneActions() {
  return <div className="row-actions">
              <PreviewCopyButton />
              <PreviewCallButton />
            </div>;
}

export function PreviewCopyButton() {
  return <PreviewAction className="action secondary square" label="Copy">
                <PreviewCopyIcon />
              </PreviewAction>;
}

export function PreviewCallButton() {
  return <PreviewAction className="action tinted square" label="Call">
                <PreviewPhoneIcon />
              </PreviewAction>;
}

export function PreviewRegistrationEmail() {
  return <div className="contact-row">
            <PreviewMailIcon />
            <div className="contact-value">
              {"pr@ird.gov.lk"}
            </div>
            <PreviewEmailActions />
          </div>;
}

export function PreviewMailIcon() {
  return <PreviewLineIcon>
              <rect x="2" y="4" width="20" height="16" rx="2">
              </rect>
              <path d="m2 5 10 8L22 5">
              </path>
            </PreviewLineIcon>;
}

export function PreviewEmailActions() {
  return <div className="row-actions">
              <PreviewCopyButton />
              <PreviewEmailButton />
            </div>;
}

export function PreviewEmailButton() {
  return <PreviewAction className="action tinted square" label="Email">
                <PreviewMailIcon />
              </PreviewAction>;
}

export function PreviewLocateIcon() {
  return <PreviewLineIcon>
          <circle cx="12" cy="12" r="8">
          </circle>
          <circle cx="12" cy="12" r="3">
          </circle>
          <path d="M12 1v3m0 16v3M1 12h3m16 0h3">
          </path>
        </PreviewLineIcon>;
}

export function PreviewAddressBadge() {
  return <span className="badge ">
            <PreviewLocationIcon />
            {"Address only"}
          </span>;
}

export function PreviewLocationIcon() {
  return <PreviewLineIcon>
              <path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z">
              </path>
              <circle cx="12" cy="10" r="2.5">
              </circle>
            </PreviewLineIcon>;
}

export function PreviewRegionalDirections() {
  return <div className="row-actions">
            <PreviewCallButton />
            <PreviewSearchMapsButton />
          </div>;
}

export function PreviewSearchMapsButton() {
  return <PreviewAction className="action secondary" label="Search in Maps">
              <PreviewLocationIcon />
              {"Search in Maps"}
            </PreviewAction>;
}

export function PreviewGlobeIcon() {
  return <PreviewLineIcon>
            <path d="M14 3h7v7m0-7L10 14M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5">
            </path>
          </PreviewLineIcon>;
}

export function PreviewWebsiteSymbol() {
  return <div className="symbol green">
            <PreviewWebsiteIcon />
          </div>;
}

export function PreviewWebsiteIcon() {
  return <PreviewLineIcon>
              <circle cx="12" cy="12" r="10">
              </circle>
              <ellipse cx="12" cy="12" rx="4" ry="10">
              </ellipse>
              <path d="M2 12h20">
              </path>
            </PreviewLineIcon>;
}

export function PreviewLockIcon() {
  return <PreviewLineIcon>
            <rect x="4" y="10" width="16" height="12" rx="2">
            </rect>
            <path d="M7 10V7a5 5 0 0 1 10 0v3">
            </path>
          </PreviewLineIcon>;
}

export function PreviewOfficialBadge() {
  return <span className="badge good">
            <PreviewVerifiedIcon />
            {"gov.lk"}
          </span>;
}

export function PreviewDocumentSymbol() {
  return <div className="symbol ">
            <PreviewDocumentIcon />
          </div>;
}

export function PreviewDocumentIcon() {
  return <PreviewLineIcon>
              <path d="M14 2H5a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V9Z">
              </path>
              <path d="M14 2v7h7M7 13h10M7 17h10M7 8h2">
              </path>
            </PreviewLineIcon>;
}

export function PreviewDocumentActions() {
  return <div className="button-row">
          <PreviewViewButton />
          <PreviewDownloadButton />
        </div>;
}

export function PreviewViewButton() {
  return <PreviewAction className="action secondary" label="View">
            <PreviewViewIcon />
            {"View"}
          </PreviewAction>;
}

export function PreviewViewIcon() {
  return <PreviewLineIcon>
              <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8S1 12 1 12Z">
              </path>
              <circle cx="12" cy="12" r="3">
              </circle>
            </PreviewLineIcon>;
}

export function PreviewDownloadButton() {
  return <PreviewAction className="action outline" label="Download">
            <PreviewLineIcon>
              <path d="M12 2v13m-5-5 5 5 5-5M3 15v6h18v-6">
              </path>
            </PreviewLineIcon>
            {"Download"}
          </PreviewAction>;
}

export function PreviewMapUnavailableIcon() {
  return <PreviewLineIcon>
              <path d="m3 3 18 18M8 8l-2 2a5 5 0 0 0 7 7l2-2M10 7l2-2a5 5 0 0 1 7 7l-2 2">
              </path>
            </PreviewLineIcon>;
}

export function PreviewLineIcon({ children }: { children: ReactNode }) {
  return <svg className="line-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{children}</svg>;
}

export function PreviewAction({ className, label, children }: { className: string; label: string; children: ReactNode }) {
  return <button type="button" className={className} disabled aria-label={label + ' — visual preview'} title="Visual sample only">{children}</button>;
}
