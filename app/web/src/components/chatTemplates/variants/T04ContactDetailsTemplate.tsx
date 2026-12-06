import { PreviewRegistrationPhone, PreviewPhoneIcon, PreviewPhoneActions, PreviewMailIcon, PreviewEmailActions, PreviewGlobeIcon } from '../shared/TemplatePreviewParts'

// Reviewed visual template. Sample evidence and disabled actions are illustrative.
export function T04ContactDetailsTemplate() {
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
