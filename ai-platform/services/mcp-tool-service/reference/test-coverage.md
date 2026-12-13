# Actual-service validation evidence and limits

All department validation checks use Member 4's actual Go service. There are no
fabricated backend responses, mock HTTP transports, fake citizens or committed
sample JSON/PDF files. Test setup may pass invalid caller arguments or incorrect
operator pins to exercise rejection; it does not replace backend behavior.

Covered with actual service/real transport:
- Four MCP tool contracts and required/unknown argument rejection.
- Actual catalogue membership, form ID/version, field format/rule preservation.
- Required NIC metadata and rules matching the actual form.
- Actual PDF content, size, versioned MCP resource and reviewed hash comparison.
- Incorrect hash/filename pins and absent pins rejecting the actual download.
- Unknown form IDs, unknown/private tools and arbitrary file-resource rejection.
- Real Go 404/405 behavior, real stdio subprocess startup from another directory.
- Explicit configuration guards and rejection of the removed startup mode.
- A genuine request deadline to the actual service and an unreachable real local
  socket returning a safe failure (OS refusal or deadline, both fail closed).

Runtime defenses retained but NOT comprehensively reproduced by current Go API:
- Malformed/duplicate JSON, wrong content type, unexpected fields/duplicate IDs,
  mismatched backend versions/rules, oversize/chunked/compressed responses.
- 401/403/429/3xx/5xx replies and malformed/oversize/unsafe-filename backend PDFs.
The actual service only emits its fixed valid responses and normal route/method
errors. We do not replace it with a fake backend or modify its code to claim
coverage. Those scenarios need agreed real-service failure support or a separate
approved integration-fault environment before they can be tested without mocks.

No private identity/consent, ownership, document-vault, draft, LLM reasoning,
public-browser or production-recovery acceptance is established by this suite.
The lower test count reflects removal of mock/synthetic tests, not a replacement
claim that fewer real-service cases cover every previous injected failure.

CI starts the pinned service and fails if startup or validation fails. The local
runner exercises the same sequence. Hosted GitHub status is known only after
these changes are pushed and the workflow actually runs.

HTTP transport tests (also against the real Go service, no mocks):
- tests/unit/test_config.py: settings defaults, ranges, token rules, internal
  hosts, non-loopback bind, plain-HTTP internal host rule.
- tests/unit/test_cache.py: TTL cache hit, expiry, zero seconds, keys, full clear.
- tests/integration/test_http_transport.py: real subprocess over HTTP with a
  bearer token, 401 without or with a wrong token, open /healthz, two concurrent
  clients, startup without a token, citizen ticket header read and never logged.
- tests/integration/test_department_cache.py: real counting network transport
  shows cached reads skip repeats, the PDF is always downloaded, 0 turns it off.
