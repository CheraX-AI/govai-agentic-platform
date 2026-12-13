# Real department HTTP integration

Target: Member 4's actual Go service, commit
417d923bd51a46cefd20eb29ea4c2d0633d4dc6d in the separate repo CheraX-AI/govai-demo-department-service (deployed on Heroku). No new mock backend is part of this change.

## Runtime and limits

- Start the standalone Go service from its own source folder with `go run ./cmd/api`.
  Go 1.26 or newer is required; default bind is 127.0.0.1:5004. No credentials,
  database or other GovAI services are required.
- Keep it running in a separate terminal. The MCP check script connects to the
  configured URL; it does not start, stop, reconfigure or replace that process.
- The only MCP startup mode is department-http. It requires GOVAI_DEPARTMENT_BASE_URL
  and GOVAI_DEPARTMENT_PINS_FILE. Optional GOVAI_DEPARTMENT_CA_FILE supplies a CA for
  HTTPS. The server remains stdio; the old mock startup mode is rejected.
- HTTP is allowed only on loopback or configured internal hosts; other origins,
  such as the Heroku URL, require HTTPS with certificate verification. Origins cannot include userinfo,
  query, fragment or an API path. No redirects or implicit environment proxies.
- Body size remains bounded at 64 KiB, each HTTP operation has a deadline, and
  MCP tool calls retain a five-second overall deadline. No automatic retries or
  fixture fallback. The adapter closes its HTTP client at MCP lifespan shutdown.

## Matching the actual API

The catalogue provides allowed form IDs and current versions. The adapter uses
bounded safe identifiers, then verifies catalogue membership and matching form
ID/version before accessing a form. It no longer hard-codes TIN inside the HTTP
adapter or MCP tool input schema. Member 4 currently implements one form only;
multi-form live behavior has not been verified against another real backend.

Form fields support name, type (string/date), required and optional format
(date/email). Format/type combinations, unknown properties, duplicate field names,
duplicate JSON keys and oversize arrays are rejected. Unsupported future rule
types fail closed; they must not be silently discarded.

Requirements preserve validation_rules and compare them to the matching form's
field definitions. Entries in required_documents map to required=true because
this actual API exposes a required list with no optional flag. Canonical lowercase
document_type=nic and the title are preserved. Future optional-document semantics
need a revised contract, not a guessed default.

The department does not provide labels or profile/account/citizen-input provenance.
HTTP results do not fabricate expected_source values or confirmed identity claims.
Agent DTO/source mapping remains a separate agreement with Member 1/core owners.
Core must validate completed draft values and ownership independently; transporting
format=email is not evidence that an entered email or NIC has been verified.

## PDF handling

The actual service returns application/pdf with a safe attachment filename,
demo_tin_registration_v1.0.pdf. It supplies no form_document JSON, version header
or advertised expected hash. The adapter no longer requires those absent fields.
It validates content type, bounded bytes, attachment filename and basic PDF
header/EOF. These are basic checks, not full PDF structural/malware analysis.

reference/department-document-pins.json records the digest and filename from the
reviewed committed PDF, keyed by form ID/version, plus its source revision.
CLI HTTP mode requires reviewed pins for document reads. A mismatch fails closed;
update pins only after reviewing a legitimate new document/version with Member 4.
Do not regenerate the expected digest from an untrusted download and call it a pin.

The PDF result identifies hash_verification=reviewed_pin and returns a versioned
govai-department://forms/{form_id}/{version}/document MCP resource URI. A resource
for a noncurrent version is rejected rather than returning another version's PDF.
The resource is read through MCP; no arbitrary local file or download URL is used.

Direct injected adapters without reviewed pins may explicitly report
hash_verification=calculated_only. That reports a calculated digest/within-process
same-version consistency, not independent expected-hash verification. CLI HTTP
mode never silently falls back to calculated-only PDF acceptance.

## Checks

From the MCP service folder, with the actual Go service running:

```powershell
.\.venv\Scripts\python.exe scripts/check_live_department.py --base-url http://127.0.0.1:5004

$env:GOVAI_DEPARTMENT_LIVE_URL = 'http://127.0.0.1:5004'
$testTemp = Join-Path $PWD ('.venv\pytest-temp-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -m pytest -q --basetemp "$testTemp" tests
Remove-Item Env:\GOVAI_DEPARTMENT_LIVE_URL
```

The script launches an actual MCP stdio subprocess using the installed package,
calls all four tools, reads the versioned PDF resource, verifies the reviewed
digest and checks unsafe arguments/unknown forms. It makes no LLM calls or citizen
data/draft writes. The required actual-service tests also verify formats, rules and the real
Go handler's 404/405 behavior. They use LIVE_URL or default loopback and fail
if the service is absent; none are silently skipped.

The old MockTransport/synthetic-profile helpers, sample files and fake tests are
removed. Tests connect to the actual Go API; CI builds and starts the reviewed
source automatically. Some malformed-response/fault-injection cases cannot be
reproduced by its current endpoints. See test-coverage.md for the exact limits.

The screenshot's gender, nationality, language, address, district/province and
mobile fields are not in this actual service revision. Do not claim those are
implemented or invent dropdown rules. This update does not add private citizen
tools, real consent/delegation, a core draft backend or Member 1's agent bridge.
