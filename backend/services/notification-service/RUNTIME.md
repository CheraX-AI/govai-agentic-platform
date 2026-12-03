# Notification runtime and live-test handoff

## Current state

Background consumers, PostgreSQL storage and durable email workers are implemented.
Notification-service obtains a verified recipient from auth-service through a
protected internal HTTPS endpoint. Notification-service has no Keycloak client,
Keycloak client secret, browser cookie or access to the auth database.

The local tests use synthetic accounts and authorization values. No live credentials
need to be inspected. Nothing in this guide authorizes changes to the shared VM.

## Recipient contract

POST /internal/notifications/recipient on auth-service accepts a strict JSON object
with event_id, issuer and subject. It requires actual HTTPS and an independent
service-to-service bearer token, rejecting browser Origin headers. Unknown or
duplicate JSON fields and oversized bodies are rejected. At most two lookups run
concurrently; provider calls have bounded timeouts. Responses are never cached.

Before returning an email, auth verifies that the committed auth outbox event,
citizen profile and registration operation all match the issuer and subject. It
then reuses auth's existing ownership-checked provider adapter to confirm that
the account is enabled and its current email is verified. This endpoint neither
updates accounts nor passes Keycloak credentials to notification-service.

A successful reply echoes event_id, issuer and subject and includes email. The
client checks every reference and validates the address. Unauthorized requests
receive 401; missing/unowned/unverified recipients receive 404; dependency failures
receive 503 with no upstream body or recipient details. Redirects and untrusted TLS
are rejected by the client. Events contain identity references, never email addresses.

## Configuration supplied by the deployment operator

All new functionality defaults to disabled. Do not inspect existing secret values
or reuse a Keycloak secret as a service token. The operator supplies a new random
service token, at least 32 characters, independently to each service's private
configuration. Keep /internal/notifications/recipient unavailable through the public
reverse proxy and accessible only to the notification service's private network.

Auth-service needs its existing working registration/provider configuration and
auth database, plus these explicit flags:

| Setting | Purpose |
| --- | --- |
| AUTH_NOTIFICATION_EVENTS_ENABLED=true | Enable committed login/account event outbox publishing |
| AUTH_NOTIFICATION_RECIPIENT_ENABLED=true | Mount the protected internal endpoint |
| AUTH_NOTIFICATION_RECIPIENT_TOKEN | Independent service token, supplied privately by operator |

Startup rejects endpoint enablement without registration, notification events and
HTTPS enabled. It reuses auth's configured provider adapter without requesting new
realm grants or reading credentials during local preparation.

Notification-service needs its RabbitMQ consumer configuration and:

| Setting | Purpose |
| --- | --- |
| NOTIFICATION_PROCESSING_ENABLED=true | Start background consumers |
| NOTIFICATION_DATABASE_ENABLED=true | Use the dedicated notification database |
| NOTIFICATION_TRUSTED_ISSUER | Exact public issuer used by auth events |
| NOTIFICATION_AUTH_RECIPIENT_URL | Exact HTTPS URL ending /internal/notifications/recipient |
| NOTIFICATION_AUTH_RECIPIENT_TOKEN | Matching service token supplied privately by operator |
| NOTIFICATION_AUTH_CA_FILE | Optional CA for verified internal HTTPS |
| EMAIL_ENABLED=true | Start email delivery workers with configured SMTP transport |

Apply the dedicated notification schema migrations, including 002_email_worker.sql,
with the migration owner. Runtime uses govai_notifications_app, not database-owner
credentials. Local loopback PostgreSQL port is 55433. Deployment needs verified TLS,
private network access and protected storage. New accounts default to in-app on,
email off: opt the test owner into email before generating the event.

## Local checks without real credentials

Run from the repository root:

```powershell
docker build --target checks -t govai-auth-checks:local -f backend/services/auth-service/Dockerfile backend
docker build --target checks -t govai-notification-checks:local -f backend/services/notification-service/Dockerfile backend
.\backend\services\auth-service\scripts\test-notification-outbox.ps1
.\backend\services\notification-service\scripts\test-postgres.ps1
.\backend\services\notification-service\scripts\test-sandbox-flow.ps1 -LocalSMTP
```

The final check uses the actual notification app lifecycle, real disposable RabbitMQ
and PostgreSQL, a synthetic protected auth HTTPS endpoint and a local SMTP receiver.
It publishes two identical events and verifies two ACKs, one inbox row, one delivery
intent, one SMTP attempt and persisted acceptance. Auth handler tests separately
verify authorization, HTTPS, strict input and failure responses; real auth PostgreSQL
tests verify event/profile ownership. Existing provider tests verify account ownership
and current verification state. This is not a real app login or a deployed-system test.

Fixtures expose no host ports and do not share existing application volumes. Only
the script's randomly named containers and temporary files are cleaned up. The
LocalSMTP option does not read an SMTP environment file or contact Mailtrap.

An operator can run -Send separately with their private Mailtrap settings if desired;
each run represents a new synthetic event. Inspect any ambiguous SMTP outcome before
resending. The agent has not accessed these credentials for the new endpoint tests.

## Processing and limits

Security and normal events have separate consumer and email-worker lanes. Storage
commits deduplication, inbox visibility and any eligible email intent before ACK.
Database outages hold events unacknowledged rather than rapidly exhausting the
broker redelivery budget. Invalid/conflicting events use the topology's DLQ route.

Email attempts are leased and fenced in PostgreSQL before lookup or SMTP. Retryable
failures allow three total attempts with 30-second backoff. Ambiguous acceptance
and expired/interrupted attempts are held as unknown for review. Terminal failures
create an atomic PostgreSQL dead-letter report. A leased dispatcher publishes it
to notifications.dead/failed with mandatory routing, persistent delivery and confirms.
Unroutable/unconfirmed reports remain pending; a lost confirmation may duplicate
the same delivery ID. These retries never resubmit email. Opt-outs are not failures;
unknown SMTP acceptance remains held for review. Email completion never changes read state.
A custom operations interface remains outside this implementation.

/api/ready reports the notification processing pipeline's schema and consumer
readiness, not successful SMTP delivery, provider availability or citizen API
registration. The optional citizen API and browser proxy are implemented; operators
must configure their HTTPS endpoint, public signing-key trust and allowed token client.

## Review and deployment sequence

1. Complete local checks and review the changes in the feature branch.
2. Open/update a pull request targeting Dev and record live testing as pending.
3. After review and required checks, merge into Dev when the team approves.
4. Prepare an explicit deployment plan identifying the exact images, isolated
   notification database and broker, private networking, migration steps and rollback.
5. Coordinate approval before deploying the reviewed Dev version to the shared VM.
   Preserve its dirty deployment checkout and all unrelated services/volumes.
6. Verify the services and flags, create a dedicated account in the app, verify its
   email, enable email notifications, and perform a real login.
7. Trace that login's auth outbox event, broker route, inbox entry and email capture.

Creating and verifying a test account can happen earlier. Logging in will not
exercise this pipeline until the deployed services are connected. Mailtrap sandbox
captures mail in Mailtrap; an actual personal inbox requires a configured live sender.

## Dev merge migration compatibility

The merged auth database keeps registration-expiry migration 7 and uses notification
migrations 9/10. The explicit owner-only auth migrate-outbox command upgrades exact
legacy notification ledger entries 7/8 transactionally, preserving SQL checksums and
stored events. Apply that command before registration expiry when upgrading an old
notification database; API startup never changes migration history. The local fixture
verifies legacy upgrade, both features together and repeated migration/readiness.

## Citizen API and browser connection

Apply 003_email_dead_letters.sql along with the earlier notification migrations.
The runtime account cannot migrate. NOTIFICATION_CITIZEN_API_ENABLED=true requires
processing and HTTPS. Supply API_TLS_CERT_FILE/API_TLS_KEY_FILE, the exact
NOTIFICATION_TOKEN_AUDIENCE and comma-separated NOTIFICATION_TOKEN_CLIENTS from the
existing token contract, and optionally NOTIFICATION_TOKEN_CA_FILE for public JWKS.
No new Keycloak client secret is used. NOTIFICATION_HEALTHCHECK_URL must resolve
inside the container and match a DNS/IP SAN in its listener certificate.

On auth-service, set WEB_NOTIFICATIONS_ENABLED=true, WEB_NOTIFICATIONS_URL to the
private HTTPS /api/notifications endpoint and WEB_NOTIFICATIONS_CA_FILE if needed.
Keep both services' certificates valid; never disable verification. The browser
continues to use its existing VITE_AUTH_API_URL and cookie-session/CSRF contract.
No database, SMTP or broker secrets belong in frontend configuration.

POST /api/v1/web/notifications accepts one action: list (optional cursor), unread,
read (id), preferences, or save_preferences (email_enabled and in_app_enabled).
Every operation requires the existing browser session, exact Origin, X-GovAI-Web
and X-CSRF-Token. Auth forwards only a server-held access token to the fixed API;
notification-service independently verifies token signature and owner scope.

Local regressions cover the gateway, real signed JWT API authorization, storage,
read state, preferences and confirmed/unroutable failure reports. The assembled
deployment still needs the team's real-account login acceptance test.
