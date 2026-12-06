import { PreviewVerifiedIcon, PreviewOfficeSymbol, PreviewCopyAddressButton, PreviewPhoneIcon, PreviewLocateIcon, PreviewSearchMapsButton, PreviewMapUnavailableIcon, PreviewLineIcon, PreviewAction } from '../shared/TemplatePreviewParts'

// Reviewed visual template. Sample evidence and disabled actions are illustrative.
export function T08FallbackStatesTemplate() {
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
