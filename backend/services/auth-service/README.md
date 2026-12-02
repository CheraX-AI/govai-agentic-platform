# GovAI Go/Gin authentication backend

## Current implementation

The local HTTPS service provides registration, mobile/Postman login, JWT/RBAC,
refresh/revocation and encrypted browser sessions. Features require explicit
configuration and remain disabled by default. Keycloak owns passwords and identity;
Go owns application profiles and session custody in a separate PostgreSQL database.

- [Registration API/runtime](docs/GA-48-registration-runtime.md),
  [HTTP contract](docs/GA-48-registration-http.md),
  [administrative adapter](docs/GA-48-admin-adapter.md), and
  [orchestration/persistence contract](docs/GA-48-registration-orchestration.md).
- [Application PostgreSQL](docs/GA-48-postgresql.md) and
  [combined database/Keycloak tests](docs/GA-48-postgresql-keycloak-integration.md).
- [Mobile/Postman login](docs/GA-48-login.md),
  [JWT/RBAC](docs/authorization.md), and [shared middleware](../../pkg/authn/README.md).
- [Refresh, browser sessions and logout](docs/GA-50-token-management.md),
  [Postman instructions](docs/GA-50-local-postman.md), and
  [rollout configuration](docs/GA-50-local-rollout-review.md).
- [HTTPS startup](../../../infrastructure/keycloak/HTTPS-SETUP.md),
  [application database setup](../../../infrastructure/postgres/auth/README.md), and
  [Keycloak PostgreSQL startup/rollback](../../../infrastructure/postgres/keycloak/README.md).

## Verification and remaining work

As of 2026-10-31, backend unit/vet/race checks and isolated PostgreSQL/Keycloak/TLS
integration tests passed. Registration coverage includes duplicates, atomic NIC
claims, profile failures, reconciliation, SMTP uncertainty and pool/service reopen.
Token/session coverage includes rotation/reuse, expiry, client isolation, encrypted
custody, concurrent claims, CSRF, local logout and durable revocation recovery.
These do not establish every process-kill or uncertain-commit recovery scenario.

User-confirmed local Postman results, also observed in request status metadata:
login/refresh 200, revoke 204, revoked refresh 401; web login/session/CSRF 200,
web refresh/logout 204 and session after logout 401. Schema readiness passed;
the observed recovery queue had no pending/running/attention jobs. These are
historical verification results, not a claim that services are always running.
After the Keycloak PostgreSQL cutover, the user additionally confirmed existing
account login returned 200 with an access token.

Remaining work:

- Review/merge and actual React/mobile registration, login, protected access,
  refresh and logout integration. Postman does not prove browser SameSite/CORS
  enforcement or mobile secure storage. Current web test origin is
  `https://localhost:5001`; deployed origins must be agreed with teammates.
- Chat is not served by auth-service itself: browsers use `/api/v1/web/chat`
  (forwarded to core-service); mobile and API clients call core-service
  `/api/chat/message` directly. Bearer `/me` is not a cookie-authenticated route.
  Web chat accepts an optional `conversation_id` (lowercase UUID) next to `message`
  and forwards it to core-service, which creates IDs and checks ownership; the reply
  carries core's `conversation_id`. Malformed ID: 400 `invalid_conversation_id`;
  unknown or another citizen's: 404 `conversation_not_found`. auth-service never
  creates an ID or forwards a user ID.
- Operational reconciliation, broader crash/unknown-commit tests, deployment TLS,
  secret/key rotation, backups and distributed abuse controls. Rate limits remain
  process-local; maintenance commands have no scheduler/alert delivery configured.
- Password recovery backend is implemented; custom reset-page routing/UI integration, account-email-loss recovery and theme work remain pending.

## Accepted prototype limitations

Custom form login uses HTTPS Go-to-Keycloak Direct Grant, with the RFC 9700
conflict documented in the [architecture/API plan](docs/GA-48-registration-plan.md).
HTTPS does not eliminate that protocol limitation. NICs are self-declared;
uniqueness is per normalized number, not proof of a unique or verified citizen.

The registration service account can manage other users within its registration
group, including credentials. This is accepted trusted administrative authority
for the prototype, not operation-level isolation. The original
[permission experiment](docs/GA-48-permission-experiment.md) and
[group experiment](docs/GA-48-group-permission-experiment.md) preserve the
FAIL_UNSAFE evidence for the stricter isolation requirement. Lifecycle and combined
harness documents retain reproduction instructions and their original test limits.

Logout ends local browser custody and attempts client refresh-token revocation;
it does not promise global SSO/device logout or immediate invalidation of offline
JWTs. Unknown refresh outcomes may leave a provider credential until expiry.
No complete production-security or full-story completion claim is made.

Commit source, tests, contracts, module checksums and reproducible setup files.
Keep real environment files, tokens, private keys, exports, dumps, logs and local
state outside Git. Frontend/mobile/Python/RAG files belong to their teammates.
## GA-91 password recovery — in progress

Agreed UI: enter old/new NIC, receive a reset link at the registered verified
email, display a masked email, and submit the new password in the custom app.
Masked email intentionally reveals account existence/domain and up to two local
characters; short local parts are entirely masked. NIC is self-declared, never
proof authorizing password changes. Email-access-loss recovery stays deferred.

Implemented components:

- `internal/features/recovery`: redacted 256-bit tokens, canonical parsing, hash-only storage
  boundary, transient password wrapper, masked-email helper and injected service.
- `internal/external/postgres`: optional migrations 004/005/006, immutable email/operation binding and one-way atomic token claims with
  database expiry; HMAC NIC lookup joins saved issuer/subject/operation ownership.
- `internal/external/keycloak/recovery.go`: saved-operation ownership and enabled/verified
  checks before recipient lookup, password update and separate session logout.

Service request order: lookup -> verified recipient -> challenge issue -> mail.
The configured HTTPS link carries the token in its fragment. Frontend must read
and remove the fragment, then submit the token in an HTTPS body; this backend does
not yet provide that page. Challenge metadata uses a dedicated HMAC key to bind
email and saved identity/operation. Reset claims first, rechecks the email binding,
revokes local sessions, resets the password, logs out provider sessions, fences local sessions again and records
completion. Unknown results stay spent/attention and must not retry the mutation.
SMTP failure attempts to invalidate the token; storage failure can prevent cleanup.

Verification: offline tests/vet and focused race checks passed. Real disposable
PostgreSQL tests passed expiry, migration replay, one winner across twenty claims,
replay rejection, permissions, old/new NIC and issuer/profile isolation. Synthetic
HTTPS/service tests passed ownership/account-state checks, payload/redaction,
callback restrictions, changed-email rejection, ordering and dependency failures.

Remaining before local activation: backup and review the local rollout; ensure all web instances use the guard. Operational storage/provider-outage reconciliation and deployed shared rate enforcement remain limitations. Offline JWTs may still
last until expiry. Migrations 004/005/006 are now applied to the local application database after explicit approval; recovery endpoints are enabled over HTTPS. No existing user password was changed during rollout.
API reference: https://www.keycloak.org/docs-api/26.8.1/rest-api/index.html
Recovery adapter evidence: a hash row and immutable operation/email-tag row commit
in one transaction. The service challenge adapter requires metadata on claim;
legacy hash-only rows cannot authorize service resets. Real PostgreSQL race tests
passed binding round-trip, concurrent claim/replay and denied runtime metadata
updates/deletes. The Keycloak provider wrapper fixes issuer to its configured realm.

`recovery.SMTPMailer` submits text emails without logging/persisting bearer links.
Remote servers require verified TLS 1.2+ STARTTLS; explicit plaintext development
mode accepts literal loopback addresses only and prohibits authentication. Synthetic
SMTP tests passed plaintext-loopback/trusted-TLS delivery, certificate rejection,
STARTTLS downgrade rejection, cancellation and header-input checks. These are not
yet live Mailpit or combined recovery lifecycle evidence. A post-DATA QUIT failure
does not retry an already accepted message. SMTP outcome ambiguity still requires
the pending durable recovery policy before enabling the route.
Recovery-aware web sessions: optional migration 006 stores HMAC identity cutoffs
and immutable cookie/login-order bindings. `RecoveryWebStore` rejects legacy
unbound cookies and direct unfenced creation. `websession.Start` detects this
store and captures a database sequence mark before calling provider login.
Identity-scoped transaction locks serialize reset cutoffs with cookie binding
and refresh completion. Load/CSRF/refresh check the cutoff; physical ciphertext
cleanup is separate. A second cutoff after provider reset/logout rejects logins
that started during the reset window. New logins after the final cutoff work.

All instances must use the same dedicated stable fence key and guarded store before
recovery routes are enabled. Mixed old/new instances can bypass revocation; enabling
the guard requires re-login for existing cookies. This is implemented but not wired
into local application composition/configuration. It does not invalidate offline
bearer JWTs or replace Keycloak logout. Isolated PostgreSQL race tests passed
cross-pool cutoff persistence, pending-login rejection, refresh/reset races,
identity isolation and legacy-cookie rejection. Web service tests confirm the
marker precedes password login and marker failure prevents the provider call.
### Recovery HTTP contract (opt-in runtime implemented; approved local setup enabled)

Paths registered only when recovery is explicitly enabled:

| Method/path | JSON body | Success |
|---|---|---|
| POST `/api/v1/auth/forgot-password` | `nic` | 202: `status: received`; matching accounts additionally return `masked_email` |
| POST `/api/v1/auth/reset-password` | `token`, `new_password`, `confirm_password` | 204 with no body |

Direct HTTPS and application/json are required. Unknown/duplicate/missing/wrong-type
fields, trailing JSON, invalid Unicode and oversized bodies are rejected. The
4096-byte request cap preserves bounded password/token input. Password confirmation
and local minimum bounds run before the token can be claimed; Keycloak enforces
its actual password policy. Recovery handlers return no cookies or raw credentials,
set no-store/no-cache/no-referrer and return only fixed error codes.

`NewLocalRecoveryHandler` configures 5/IP/15m plus one attempt/NIC/minute for request
and resend, and 10/IP/15m plus three attempts/token/15m for reset. Unknown accounts
also consume NIC cooldown. Counters are HMAC keyed, bounded to 4096 entries and
four concurrent requests per limiter. Only the direct socket source is trusted;
forwarded headers do not bypass limits. A limited request returns 429 and
`Retry-After` in seconds. These limits are process-local and reset on restart.
Browser Origins must match the configured web origin. Recovery CORS permits only
POST and Content-Type, exposes Retry-After/X-Request-ID and does not grant credentialed CORS. Postman requests may omit Origin.

Handler race tests passed HTTPS/origin/media boundaries, parsing, confirmation,
Unicode preservation, safe errors/panic handling, NIC normalization/cooldown and
IP/token limits. A 400 `invalid_or_expired_reset` is used for rejected challenges;
503 `recovery_unavailable` does not prove that no provider mutation occurred.
Unknown outcomes must not trigger automatic credential replay. Local Postman status evidence is now confirmed below; isolated combined evidence remains recorded separately.
### Isolated combined recovery evidence — 2026-11-01

`TestRecoveryLive` uses a fresh labelled Keycloak 26.8.1/Mailpit pair, private CA,
loopback-only HTTP/SMTP ports and a newly created PostgreSQL test database. Its
setup/observer is separate from the scoped registration/recovery actor; no broad
manage-users role is granted to that actor. Existing GovAI users/settings and the
existing application database are never targeted. The new SQL database is removed
on completion; test containers stop and their volumes/TLS state remain private.
Historical FAIL_UNSAFE group-authority verdicts are unchanged.

Final live run passed: actual registration and email verification, HTTP forgot
request/masked response, real Go SMTP/Mailpit reset-link delivery, persisted bound
token, HTTP reset 204, old password rejection/new password login, rejected old
provider refresh and guarded web cookie, confirmation/reuse/expiry rejection,
changed-email rejection without password mutation, real Keycloak password-policy
rejection, resend cooldown, unknown NIC response, and SMTP failure with spent
challenge. Structured logs contained no captured messages. The first run used an
incorrect expected HTTP status for the upstream token endpoint; correcting that
assertion to OAuth invalid_grant/400 was necessary, not a password implementation
change. The final expanded run also included SMTP failure and live resend cases.

Reproduce from the auth-service directory (Docker and private development SQL
settings required; creates isolated resources):

```powershell
$env:GA91_RECOVERY_LIVE = '1'
$env:GA91_RECOVERY_STATE_DIR = Join-Path $env:TEMP ('govai-ga91-recovery-' + [guid]::NewGuid().ToString('N'))
try {
    go test ./internal/permissionlab -run '^TestRecoveryLive$' -count=1 -v
} finally {
    Remove-Item Env:\GA91_RECOVERY_LIVE,Env:\GA91_RECOVERY_STATE_DIR -ErrorAction SilentlyContinue
}
```

The state directory must be new and outside Git; it contains private TLS material.
The recovery harness alone publishes its Mailpit SMTP port to literal loopback;
other harness modes keep their previous port configuration. Ordinary tests skip
this live test. A dummy HTTPS reset-page URL is inspected, never opened; real
frontend/deep-link navigation remains pending. The test exercises real guarded SQL
session storage, not a complete browser application or mobile UI. Offline access
JWT lifetime and accepted group-wide administrative authority remain limitations.
Unknown provider results and database outages still require operational recovery;
SMTP failure here is a closed local port, not every possible delivery ambiguity.
Runtime composition/configuration and route wiring are implemented and tested;
the approved local rollout below applied the optional migrations and enabled the routes.
### Runtime rollout (approved and applied locally on 2026-11-01)

`cmd/api` reads recovery settings from the service's single ignored `.env` (its
"Password recovery" section). Defaults keep recovery disabled. Enabling it requires registration/admin and web configuration,
the same issuer, API TLS, independent 32-byte base64 binding/fence/rate keys, an
HTTPS reset-page URL and approved web origin, and SMTP settings. See placeholders
in `.env.example`. Secrets are never supplied by public requests or printed.
Missing checksummed migrations or unsafe configuration prevent startup.

Before a separately approved rollout, stop the API, take a private SQL backup and
preserve existing environment keys. Explicit commands (from this service directory):

```powershell
go run ./tools/db migrate-recovery
go run ./tools/db check-recovery
```

Migrate-recovery adds optional migrations 004/005/006, preserving existing users,
profiles and passwords. Migration 006 **revokes existing active/refreshing browser
cookies once**. Enabling the guard rejects unbound cookies; users must log in again.
It uses the same stable fence key on every instance. `RECOVERY_ENABLED=false`
disables only reset routes while a configured fence key keeps the guard active.
Once migration 006 exists, web startup without that key fails closed. Do not remove
or regenerate the key or deploy a mixture of guarded and old instances as rollback.
To stop offering recovery, disable the routes and preserve guarded session handling.
Recovery-aware metadata cascades when an owner-authorized web-session cleanup
removes an expired parent; normal application roles cannot delete these rows.

The existing Mailpit container has only its inbox port published. A separate,
pinned, persistent reset-email sink is prepared so existing messages/container and
Keycloak verification SMTP settings stay untouched. From the repository root:

```powershell
docker compose -f infrastructure/keycloak/compose.recovery-mail.yaml up -d
```

It uses the built-in bridge (no new default address-pool allocation), SMTP on
127.0.0.1:1026 and reset inbox http://localhost:8026. Set recovery SMTP host to
127.0.0.1, port 1026, from noreply@govai.test, explicit dev plaintext true, no auth.
The original Keycloak verification inbox remains on 8025. Do not confuse the two.
The frontend reset page is not implemented here: local Postman tests can extract
the fragment token from the emailed link without pretending a working UI exists.

Latest checks: runtime config/redaction, disabled-route guard retention, route/CORS,
SQL readiness, full offline tests/vet and focused race suites passed. The updated
live harness also passed application recovery/guarded-web composition and all
previous lifecycle assertions. Repeated retained test bridges exhausted Docker's
default allocation pool; recovery-mode tests now use a fresh explicit /28 bridge,
with loopback-only published ports, preserving old resources. One intermediate
internal-network attempt did not expose the host test ports; the final bridge
configuration passed. Other historical harness modes retain their previous setup.
The user explicitly approved local activation after the preparation checks. A private
custom-format SQL backup restored into a separate isolated verification database;
profile and registration-journal fingerprints matched both backup and current data.
The verification database was removed afterward. Migrations 004/005/006 applied;
private recovery settings and key backup remain ignored. Existing users/passwords
were preserved; legacy browser sessions were revoked as documented. No commit/push occurred.
### Current local verification and next manual test

API runs on https://localhost:5001 with recovery and guarded browser sessions.
`go run ./tools/dev-auth recovery-check` checks fixed loopback readiness, invalid
recovery bodies and local-origin CORS using the trusted CA; it never sends a real
NIC/password/token or reads email contents. That check, login/session boundary
checks, SQL recovery readiness and the reset inbox API passed after rollout.
Existing GovAI inspection still reported five users. Full password-reset behavior is exercised by the isolated live harness. The user also completed local Postman reset/login/reuse checks below.

Send POST https://localhost:5001/api/v1/auth/forgot-password with application/json
and `nic` set to a registered, email-verified test account's NIC. A matching ready
profile returns 202 with masked_email; unknown accounts return received without a
mask. Check reset inbox http://localhost:8026. Its link currently points to the
configured local `/reset-password` URL; there is no frontend reset page here yet.
For Postman, copy the fragment token into the reset JSON body's token field and
submit new_password plus confirm_password to the reset endpoint. Never share the
link/token or add credentials to tracked Postman examples. Existing Keycloak
verification emails continue using the separate inbox on 8025. Real frontend/mobile
link navigation and deployed abuse controls remain pending.
### Local Postman results — 2026-11-01

The saved synthetic sample initially had an unverified email, so recovery returned
503 under the current fail-closed eligibility policy. `dev-auth recovery-sample-check`
reads only metadata for that exact generated test account. The explicit
`dev-auth recovery-sample-verification` action sent a fresh verification message
through Keycloak to its local inbox; it did not mark email verified or change a
password. The user completed verification before retrying.

Afterward, the user reported and agent-owned API request metadata confirmed:

| Request | Status |
|---|---|
| POST /api/v1/auth/forgot-password | 202 |
| POST /api/v1/auth/reset-password | 204 |
| POST /api/v1/auth/login with the new password | 200 |
| POST /api/v1/auth/reset-password using the same token again | 400 |

The exact 400 response-body code was not independently collected from the manual
request; deterministic and isolated live tests separately verify replay rejection.
No real user's password, raw reset token, link or credential payload was collected.
This manual test does not establish real web/mobile UI or deep-link integration,
distributed rate enforcement or production disaster-recovery readiness.
## Running the configured authentication service

Fresh checkout is not a complete identity bootstrap: configure private settings,
local TLS trust, the GovAI realm/clients/roles/SMTP, application database and
explicit migrations first. Never overwrite existing `.env*` files or regenerate
keys/passwords for a populated database volume.

Start databases and Keycloak using the current
[infrastructure guide](../../../infrastructure/keycloak/README.md), then run from
`backend/services/auth-service`:

```powershell
go mod download
go test ./...
go vet ./...
go run ./cmd/api
```

Configured local URL: `https://localhost:5001`. GET `/api/health` returns liveness;
GET `/api/ready` checks configured application database/migration readiness. These
checks do not prove Keycloak login, mail delivery or frontend integration.
The bare feature-disabled foundation defaults to HTTP port 5000; do not use that
mode to send credentials. All credential endpoints require direct HTTPS.

Native/Postman login: `/api/v1/auth/login`; browser-cookie login:
`/api/v1/web/login`. They have different header/cookie rules. See current login,
recovery and session sections. Browser endpoints have explicit origin, credentialed
CORS and CSRF policies; foundation health CORS defaults are not their configuration.

Server shutdown drains active requests; configured connection/request limits and
safe logging remain active. Run explicit database tools from this directory,
for example `go run ./tools/db check`. Apply only reviewed required migrations;
API startup does not perform destructive schema migration.

For formatting changed Go files, use gofmt on those files; `go test -race ./...`
adds concurrency checks. Live database/Keycloak tests remain opt-in and need their
isolated prerequisites. See the folder guide below for application vs tools.

## OIDC discovery and JWKS connectivity check

`tools/oidc-check` is a separate read-only diagnostic. It never runs during API
startup or health requests and does not change /health or /api/health. No admin
password, user password, client secret or token is needed. Existing local dotenv
loading and process-environment precedence apply.

From the repository root:

```powershell
cd backend/services/auth-service
$env:OIDC_ISSUER_URL = "http://localhost:8180/realms/GovAI"
$env:OIDC_CHECK_TIMEOUT = "5s"
go run ./tools/oidc-check
```

Alternatively put those settings into this service's ignored .env. Do not copy
Keycloak bootstrap credentials into the Go service. OIDC_ISSUER_URL is optional
for the API; when provided it is validated without contacting Keycloak. The
check command requires it. OIDC_CHECK_TIMEOUT defaults to 5s and must be positive,
at most 30s. This is one total deadline for discovery plus JWKS, not 5s each.

The realm identifier is case-sensitive: this user's realm is `GovAI`, so the
expected issuer is exactly http://localhost:8180/realms/GovAI. The earlier local
setup example used lowercase `govai`; use the actual realm identifier, not its
display name. Do not change realm data to make the check pass. Hostname, case,
port and trailing slash must match the provider's discovery issuer exactly.

The checker fetches issuer/.well-known/openid-configuration, compares its issuer
exactly, then fetches jwks_uri. Each JSON document is capped at 1 MiB. Redirects
are rejected. For this Keycloak integration, jwks_uri must use the same origin as
the configured issuer (a deliberately stricter policy than generic OIDC).
HTTPS uses normal certificate verification; HTTP is allowed only for localhost
or literal loopback IPs for development. URLs cannot contain user credentials,
queries or fragments. The configured issuer is trusted operator configuration,
never request input. There are no retries or credential forwarding.

Exit 0 reports matching discovery and a nonempty JWKS with key-type entries.
Exit nonzero reports a safe stage-specific configuration, HTTP, JSON, issuer,
connection/TLS, or deadline failure without raw URLs, response bodies, key
material or underlying transport errors. Check that Keycloak is running, the
realm spelling is exact, and its hostname setting agrees with the configured
issuer. A canceled/expired request does not leave background requests running.

This checks reachability and metadata shape only: it does not cryptographically
validate JWKs or JWTs, authenticate a citizen, establish API audience policy,
exercise login/refresh/logout, or enable authorization. Real JWT verification
will use a maintained OIDC/JWT library in a later phase. No PostgreSQL changes
are required. Keycloak availability remains independent from public liveness.

Run deterministic tests from this module with go test ./... and go vet ./...;
go test -race ./... checks concurrent HTTP test behavior. Tests cover exact
issuer mismatch, discovery/JWKS failures, size limits, invalid JSON, redirects,
unsafe JWKS origins, cancellation, offline providers, and bounded timeouts.

References: [Keycloak OIDC endpoints](https://www.keycloak.org/securing-apps/oidc-layers)
and [OIDC Discovery validation](https://openid.net/specs/openid-connect-discovery-1_0.html#ProviderConfigValidation).

Verification on 2026-10-27: gofmt, go test ./..., go vet ./..., and
 go test -race ./... passed. The live command above passed against
http://localhost:8180/realms/GovAI: discovery matched and nonempty JWKS was
retrieved. Existing health tests passed; no live login, JWT validation, or
Keycloak outage manipulation was performed. No identity configuration changed.

## Folder guide

| Location | Purpose |
| --- | --- |
| `cmd/api/main.go` | Start the authentication API (load config, build app, run); command remains `go run ./cmd/api`. |
| `internal/app/` | Start and stop the service: load settings, build enabled features, mount routes, run and shut down the server. |
| `internal/app/wiring/` | One builder per feature plus the shared Keycloak transport; also used by `tools/web-maintenance`. |
| `internal/config/` | Environment settings and validation. |
| `internal/http/handlers/` | Gin routes (`router.go`) and the registration, login, reset and session request handlers, with their tests. |
| `internal/features/` | Citizen features: `registration/`, `login/`, `recovery/`, `websession/`, `chatgateway/` (rules and workflows). |
| `internal/external/keycloak/` | Keycloak communication. |
| `internal/external/postgres/` | Application database operations. |
| `internal/external/postgres/migrations/` | Versioned SQL schema; existing migrations unchanged. |
| `internal/external/oidccheck/` | OIDC checks also used by configuration validation. |
| `tools/db/` | Explicit database checks/migrations. |
| `tools/dev-auth/`, `tools/oidc-check/` | Local setup and connectivity commands. |
| `tools/web-maintenance/` | Session-revocation queue maintenance. |
| `tools/permission-lab/`, `tools/keycloak-transition-check/` | Opt-in isolated experiments and transition checks. |
| `tools/internal/` | Implementation of development/experiment tools. |

Run tools from this service directory, for example `go run ./tools/db check`.
Tool arguments and environment requirements remain unchanged. Unit tests stay
beside their packages as `*_test.go` because they exercise private implementation
boundaries. Use the VS Code Testing view to navigate tests separately. No separate
routes package is introduced: router.go uses package-private handler policies.
Live Docker experiments remain opt-in; ordinary tests do not rerun them.

## Login using email or NIC

Both `POST /api/v1/auth/login` (mobile/Postman) and
`POST /api/v1/web/login` accept the preferred request:

```json
{"identifier":"YOUR_EMAIL_OR_NIC","password":"YOUR_PASSWORD"}
```

The legacy `{"email":"YOUR_EMAIL","password":"YOUR_PASSWORD"}` body remains
supported for email only. Do not send both `email` and `identifier`, or an extra
`nic` field. Phone identifiers are not supported. Old NIC suffixes V/X normalize
to uppercase; 12-digit NICs retain all digits, including leading zeros. No
old/new-number equivalence or NIC ownership verification is implied.

NIC login is available only for a ready application profile linked to the fixed
GovAI issuer and Keycloak subject. It uses the existing keyed NIC index, then
reads the current verified/enabled owned Keycloak account email and verifies the
password through the configured login client. The returned JWT must match the
resolved issuer AND subject before profile authorization. It never returns the
resolved email or NIC to the caller. No schema or database-permission change is
needed. NIC login needs the configured registration administrative adapter;
email login continues when that optional resolver is unavailable/not configured.
The accepted prototype group-wide administrative authority remains unchanged.
No additional grants or Keycloak realm settings were changed for this feature.

Existing HTTPS, cookie/CSRF, role/email, and token-custody policies are unchanged.
Wrong password, unknown/not-ready NIC and disallowed account states return the
same generic authentication failure, with no existence/contact disclosure in the
response. This does not promise indistinguishable timing. Rate limits apply to
IP and normalized supplied identifier; email and NIC aliases have separate
identifier buckets, not a unified distributed account lockout.

Automated tests cover legacy email, email/NIC identifiers, old/new NIC syntax,
ambiguous/phone rejection, redaction, resolution failure, mismatched token subject,
and both HTTP entry points. User-confirmed Postman tests after API restart returned 200 for mobile/Postman and web NIC login with a synthetic registered account. Actual frontend/mobile UI integration remains pending.

## GA-252 citizen profile details

This optional extension reuses `auth.citizen_profiles` and its unique
`(issuer, subject)` identity binding. It does not duplicate registration names,
NICs, mobile numbers, email, passwords or credential hashes. Coordinate changes
to the base profile with GA-280; authenticated HTTP endpoints belong to GA-253.

After reviewing the target database and its backup, explicitly apply and check
the extension from this service directory:

```powershell
go run ./tools/db migrate-profile
go run ./tools/db check-profile
```

Baseline migration 001 must already be installed. Citizen-details migration journal version 9 is transactional,
checksum protected, and serialized with the existing migration advisory lock.
It backfills one empty details row per existing profile and installs an insert
trigger to create that row atomically for future registrations. Replays are safe.
API startup does not run migrations. No existing migration is rewritten.

The details primary key/foreign key is `(issuer, subject)`; its index already
supports owner lookups. The runtime can insert identity columns only, and update
only permitted details/photo/revision columns. It cannot rewrite the owner,
creation timestamp, base registration profile, or migration history. Timestamp
updates and exactly-one revision increments are enforced by the database.

`internal/features/profile` defines redacted internal data types. The PostgreSQL
store provides `CitizenDetails` and `SaveCitizenDetails`; callers must supply
identity from verified authentication, never from user JSON. These are internal
persistence operations, not public authenticated endpoints. They accept only
ready registered identities and match both issuer and subject. Saving uses a
single conditional update; a stale revision returns `profile.ErrConflict` for
GA-253 to map to HTTP 409. Ordinary saves cannot change a photo object key.

`details_ciphertext` stores an encrypted JSON payload with `name_si`, `name_ta`,
`date_of_birth`, `gender`, and `address` (`line1`, `line2`, `city`). This follows
the existing registration encrypted-payload pattern and avoids plaintext copies
of personal fields. AES-GCM uses the existing data key and fresh random nonces.
Additional authenticated data binds the ciphertext to issuer, subject, and a
details-specific version label. Entirely empty details are SQL NULL.
Only a server-owned SeaweedFS object key belongs
in `photo_object_key`; uploading/replacing files is GA-254. No photo bytes belong
in this database. Keep existing keys; do not regenerate them for this migration.

Storage bounds are 200 Unicode code points for each Sinhala/Tamil name,
64 for gender, and 200/200/100 for address line1/line2/city. Optional values
can be cleared. DOB is empty or a valid ISO calendar date, year 1 or later,
not in the future. These are defensive persistence bounds, not final product
validation: required fields remain subject to the approved field contract.
GA-253 adds male/female choices and NIC/DOB correspondence checks as documented
in `api/profile.md`. Semantic validation runs in application
code before encryption; SQL checks the encrypted envelope, identity and revision.
Nothing forwards profile data to AI. Names and other sensitive details must
remain protected under GA-256.

Run unit tests with `go test ./...`. The database suite remains opt-in:

```powershell
$env:GOVAI_DB_TEST = "1"
go test ./internal/external/postgres -count=1 -v
Remove-Item Env:GOVAI_DB_TEST
```

Use the existing isolated loopback test cluster and private local settings as
described in `infrastructure/postgres/auth/README.md`. Fixtures create and remove
only their random `govai_auth_test_*` databases. New coverage checks backfill,
new registration, migration replay/checksums, grants, owner selection, non-ready
profiles, revision conflicts/concurrency, encryption, persistence, photo-reference
preservation and unchanged registration data. HTTP ownership, browser/mobile
save/relogin, and actual photo storage remain later subtasks.

## GA-253 citizen profile APIs

See [the profile API contract](api/profile.md) for routes, authentication,
configuration, examples and error codes. `PROFILE_API_ENABLED` defaults to false
and requires citizen-details migration journal version 9. Production validation accepts male/female and checks
a supplied DOB against the registered NIC's year/day encoding. See the contract
for old-format century limitations and leap-day handling. Photos and web/mobile
screens belong to later subtasks.

## GA-254 citizen profile photos

See [the photo API contract](api/profile-photo.md) for private SeaweedFS setup,
authenticated JPEG/PNG upload/read routes, the 2 MiB limit, revision headers,
replacement safety, tests and cleanup limitations. `PROFILE_PHOTO_ENABLED` is
false by default and requires the existing profile API. No live migration,
bucket or private configuration is changed automatically.

## GA-268: account events and durable publication

Implemented behind AUTH_NOTIFICATION_EVENTS_ENABLED=false by default. GovAI
auth-service owns these source events; GA-208 separately owns the notification
inbox database. No cross-service database access is introduced.

| Confirmed event | Priority | RabbitMQ queue |
| --- | --- | --- |
| citizen.login.succeeded | High | notifications.security.v1 |
| citizen.password.changed | High | notifications.security.v1 |
| citizen.email.verified | Normal | notifications.account.v1 |

Events contain stable IDs, version, trusted issuer+subject and occurrence time.
They never contain passwords, raw tokens, email addresses, NIC, IP addresses,
reset links or arbitrary message text. Priority is derived from the event type.

### Source checkpoints

Native login records an event only after credentials, JWT, role, linked profile
and expiry checks succeed. Tokens are returned only after the local checkpoint
commits; expiry is checked again afterward. Browser login commits the session,
recovery binding and event in one transaction after its recovery guard passes.
Browser wiring avoids the native recorder, preventing a second source event.
Refresh, logout, failed credentials and session reads do not create login events.

Password recovery persists a prepared checkpoint when it claims the reset token,
before requesting a Keycloak password mutation. Positive provider confirmation
commits the checkpoint and outbox event together. Pre-mutation failure cancels
the intent; uncertain provider results create no success event or automatic reset
replay. A later logout failure does not erase a confirmed password change.

Keycloak and PostgreSQL cannot share a transaction. A crash or database outage
after provider acceptance can leave a prepared/uncertain checkpoint requiring
owner review against Keycloak evidence. This code does not automatically reconcile
that uncertainty or detect password changes outside GovAI's recovery flow.

The email observer reuses registration's existing ownership-checked ReadOwned
adapter. It requires the matching enabled account's emailVerified=true, not an
email-send result. Its first startup stores a durable issuer-specific cutover;
only registrations after that cutover are watched. Older pending accounts and
email changes/reverification need an explicit future adoption policy. Confirmation,
outbox insert and completed watch commit together. occurred_at is the first
verified observation, not a claimed verification-click time. Checks are bounded
to one per second per instance; unsuccessful checks wait 30 seconds plus queueing.

### Storage and publication

Migration 009_notification_outbox.sql adds the auth-owned outbox. Migration
010_notification_checkpoints.sql adds reset checkpoints, observer settings and
email watches. Existing migrations and their checksums are unchanged. Runtime
credentials have restricted column-level grants and cannot delete/truncate these
rows. Published-row retention and owner cleanup need agreement before production;
pending events must not be discarded because the broker is unavailable.

EnqueueTx participates in the caller's transaction. Stable event/action identity
and normalized UTC microsecond times distinguish matching retries from conflicting
reuse. Separate high/normal dispatch loops claim due rows with short fenced leases
and never hold a SQL transaction open during broker I/O.

The publisher uses persistent messages, stable MessageId, mandatory routing and
publisher confirms on the notifications exchange. Only positive confirmation
without a return marks publication complete. Broker outages, unroutable messages
and lost confirmations remain pending with bounded backoff; a lost confirmation
can publish the same event again. This is at-least-once publication. Consumer-side
deduplication still belongs to GA-208/GA-267 and is not established by these tests.

App.Run cancels and joins publisher/observer workers before closing their providers
and database pool. Auth readiness requires valid schema/configuration when enabled;
it does not require RabbitMQ to be available. Requests never publish synchronously.
Feature-disabled paths do not require the optional notification tables.

### Teammate rollout and remaining acceptance

The remaining live authentication integration/test is assigned to a teammate.
No real service database has been migrated or private feature flag enabled here.
Keep GA-268 open until real login, password change and verification have been
tested with the teammate's working Keycloak setup and their events inspected.
No exactly-once external mutation, inbox UI or final email delivery is claimed.

Coordinate migration numbering and deployment with the auth-service owner. From
the auth-service directory, use private owner/runtime settings with these explicit
commands (the API never applies DDL):

    go run ./tools/db migrate-outbox
    go run ./tools/db check-outbox
    go run ./tools/db status-notifications

migrate-outbox checks the existing registration baseline and atomically applies or
verifies 007 and 008 with versioned checksums. status-notifications reports counts
of password checkpoints only; review prepared/uncertain cases before reconciliation.

Enable only after schema readiness and coordinated configuration. The trusted
AUTH_NOTIFICATION_ISSUER_URL must exactly match each enabled auth feature.
AUTH_NOTIFICATION_RABBITMQ_* uses the restricted publisher login, fixed govai vhost
and verified AMQPS by default. Local plaintext requires explicit development mode,
scheme amqp and port 5672. Do not regenerate existing credentials or share .env files.
Registration must also be enabled for the email observer to run.

### Verification and Docker

Build from the repository root:

    $dockerfile = 'backend/services/auth-service/Dockerfile'
    docker build --target checks -t govai-auth-checks:local -f $dockerfile backend
    docker build -t govai-auth-service:local -f $dockerfile backend

The build includes shared authn, chatcontract and notificationcontract modules.
The checks stage runs auth unit tests and Go analysis. The runtime is a non-root
binary-only image. No private environment files are packaged.

The isolated test helper uses generated passwords and disposable PostgreSQL 16.14
and optional RabbitMQ 4.4.0 containers, publishes no host ports, reads no private
service settings and removes only its own fixtures. Run from the repository root:

    .\backend\services\auth-service\scripts\test-notification-outbox.ps1 -Publisher

Previously completed synthetic checks covered atomic rollback/commit, concurrent
duplicates/conflicts, restricted grants, checksums, leases, native/browser source
checkpoints, confirmed/uncertain password changes, owned verification observations,
restart durability, all three broker event routes, lost confirms and outage recovery.
The latest repeat was interrupted at the user's request; it passed storage, restart,
runtime, routing and outage-down checks before cancellation. Do not describe that
interrupted repeat as a completed recovery run. Live Keycloak acceptance is pending.

Failed-login alerts, task reminders, notification preferences, SMTP retries and
templates are outside this commit. GA-269/GA-271 are tracked separately.

## Protected notification recipient handoff

The opt-in POST /internal/notifications/recipient endpoint uses HTTPS and an
independent service token. It binds the request to a committed auth outbox event,
its citizen profile and registration ownership before reusing auth's existing
provider adapter to obtain a currently verified email. It never transfers Keycloak
credentials to notification-service or changes the account. The route defaults to
disabled and must remain unavailable through the public proxy.

See [notification runtime handoff](../notification-service/RUNTIME.md) for configuration,
synthetic tests, remaining live validation and the review/deployment sequence.

### Optional migration versions after integration

Notification outbox uses journal version 7, checkpoints 8, citizen details 9,
and registration expiry 10. The original `007_*` SQL filenames and bytes are
retained for checksum compatibility. Run the explicit migration commands before
starting enabled features. Under the shared migration lock, a recognized legacy
version-7 details/expiry entry is moved to 9/10 without changing its checksum or
reapplying its SQL. Unknown checksums or occupied target versions fail closed;
never delete migration records to bypass this check. API startup does not migrate.
The optional-migration integration tests cover every application order and legacy
version-7 upgrades; they require the documented PostgreSQL test environment.

The reconciliation also recognizes the unpublished notification-only 9/10 journal
layout. Under the same migration lock, it moves recognized records through temporary
transaction-local slots into Dev's 7/8/9/10 layout. It preserves checksum, applied_at
and stored data. Unknown or duplicate checksums fail closed; no migration runs at API
startup. Real VM migrations remain a separate operator action.
