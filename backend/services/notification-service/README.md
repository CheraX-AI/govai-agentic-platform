# Notification service

The service consumes auth account events, saves notifications in PostgreSQL and
processes eligible email jobs through SMTP. Processing is explicitly opt-in.

## File layout

- `cmd/api/`: service entry point and process health check.
- `cmd/migrate/`: owner-only notification database migrations.
- `cmd/smtp-check/`: explicit synthetic Mailtrap adapter check.
- `internal/app/`: dependency wiring, lifecycle and connected application tests.
- `internal/config/`: validated runtime settings; secret values are never logged.
- `internal/messaging/`: separate security/account consumers and reconnect handling.
- `internal/notifications/`: validation, rendering and save-before-ACK processing.
- `internal/external/postgres/`: schema, inbox/preferences and durable email state.
- `internal/emailworker/`: priority lanes, leased attempts and delivery outcomes.
- `internal/recipient/`: protected auth-service HTTPS client; no Keycloak access.
- `internal/delivery/`: SMTP transport, MIME encoding and retry decisions.
- `internal/features/`: inbox and preference contracts and channel policy.
- `internal/handlers/`: health and prepared authenticated citizen API handlers.
- `templates/`: embedded, approved English text for inbox and email.
- `scripts/`: isolated local database and message-flow checks.

Application integration tests live beside the application lifecycle. No separate
test-only package or production in-memory store is needed.

## Message flow

1. Auth-service commits an account event to its outbox, then publishes to RabbitMQ.
2. A consumer validates the issuer, envelope and queue/routing key.
3. One database transaction saves the event fingerprint, inbox visibility and any
   email intent allowed by current preferences.
4. The consumer acknowledges only after commit. Matching replays are deduplicated;
   conflicting reuse of an event ID is rejected.
5. The email worker reserves a fenced attempt, requests the current verified
   recipient from auth-service, sends approved text and persists the SMTP outcome.

Successful sign-in and password change use security capacity. Confirmed email
verification uses normal capacity. New accounts default to in-app enabled and
email disabled. Security notifications remain visible in-app.

## Readiness and remaining integration

`/health` is process liveness. `/api/health` reports the broker connection.
`/api/ready` verifies the exact migration set and active consumer lanes. It is not
proof that SMTP or the identity provider is available.

The service always runs processing, email delivery and the citizen API over HTTPS;
it refuses to start unless the database, SMTP, recipient lookup and token settings
are all valid. Auth-service's browser session proxy exposes
list/count/read/preferences without giving tokens to JavaScript.
Terminal email failures create an atomic report, published persistently with
mandatory routing and broker confirmation. Lost confirmation can repeat the same
delivery ID; it never resends the email. Unknown SMTP outcomes stay held for review.
Real account acceptance and a custom operations dashboard remain deployment/team work.

## Verification

Run from the repository root with Docker Desktop. These commands use synthetic
authorization, disposable databases/brokers and a local mail receiver. They do not
read SMTP credentials, contact the VM or send external email.

```powershell
docker build --target checks -t govai-notification-checks:local `
  -f backend/services/notification-service/Dockerfile backend
.\backend\services\notification-service\scripts\test-postgres.ps1
.\backend\services\notification-service\scripts\test-sandbox-flow.ps1 -LocalSMTP
```

The flow check uses the actual notification app, a synthetic protected auth
endpoint and a local SMTP receiver. Auth endpoint and outbox ownership checks
are tested separately in auth-service. This does not claim a real app login test.

## Handoff

- [Runtime and deployment preparation](RUNTIME.md)
- [Citizen API contract](API.md)
- [Template editing and wording scope](templates/README.md)
- [Dedicated database setup](../../../infrastructure/postgres/notification/README.md)

No background processing, VM deployment, schema update or real sending is enabled
simply by building an image. The reviewed deployment configuration must enable it.
