import { PreviewVerifiedIcon, PreviewDirectionsButton, PreviewPhoneIcon, PreviewCallButton, PreviewLocateIcon, PreviewAddressBadge, PreviewRegionalDirections, PreviewLineIcon, PreviewAction } from '../shared/TemplatePreviewParts'

// Reviewed visual template. Sample evidence and disabled actions are illustrative.
export function T03OfficeDirectoryTemplate() {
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
