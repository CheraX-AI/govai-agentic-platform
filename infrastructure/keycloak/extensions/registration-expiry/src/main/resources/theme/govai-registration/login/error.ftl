<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=false; section>
  <#if section = "header">
    ${kcSanitize(msg("errorTitle"))?no_esc}
  <#elseif section = "form">
    <div id="kc-error-message">
      <p class="instruction">${kcSanitize(message.summary)?no_esc}</p>
      <#if realm.attributes['govai.registration-url']??>
        <p class="instruction">If your registration has expired, please register again. Verification links are valid for 15 minutes.</p>
        <p><a id="govai-register-again" href="${realm.attributes['govai.registration-url']}">Register again</a></p>
      </#if>
      <#if client?? && client.baseUrl?has_content>
        <p><a id="backToApplication" href="${client.baseUrl}">${msg("backToApplication")}</a></p>
      </#if>
    </div>
  </#if>
</@layout.registrationLayout>
