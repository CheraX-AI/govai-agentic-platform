# GA-208 notification database

The notification service owns the dedicated `govai_notifications` database.
The runtime role can read and write the required columns and cannot perform DDL
or delete records. The database owner runs migrations and maintenance. The
bootstrap administrator, migration owner and service login use separate
credentials. No notification queries read tables from auth-service or Keycloak.

## Local setup

Run from the repository root in PowerShell.

```powershell
.\infrastructure\postgres\notification\setup.ps1
$notificationDb = 'infrastructure/postgres/notification/compose.yaml'
$notificationEnv = 'infrastructure/postgres/notification/.env'
docker compose --env-file $notificationEnv -f $notificationDb up -d --wait notification-postgres
docker compose --env-file $notificationEnv -f $notificationDb run --rm --build notification-migrate
```

The persistent Compose volume survives ordinary stops and restarts. PostgreSQL
listens on local port 55433 by default. The generated `.env` is ignored by Git.
The initialization script creates roles on a fresh volume. Apply the migration
command after starting the database and after deploying new migrations. The tool
locks concurrent migration runs and checks each applied file's SHA-256 checksum.
Add a new numbered migration for schema changes.

For a locally started notification service, configure database access with
`NOTIFICATION_DB_HOST=127.0.0.1`, `NOTIFICATION_DB_PORT=55433`,
`NOTIFICATION_DB_NAME=govai_notifications`,
`NOTIFICATION_DB_USER=govai_notifications_app` and the local app password.
The loopback database permits `NOTIFICATION_DB_SSLMODE=disable` in development
only. For deployment use verified TLS, secret-managed credentials, a private
network and encrypted database storage and backups. Use the owner credentials
only for migrations. Opt-in background workers now use these adapters; see the notification-service RUNTIME.md. Citizen API registration remains separate integration work.

## Storage and lifecycle

- The event ID is unique across the database. A transaction writes the deduplication
  record, inbox entry and eligible email intent. Redelivery with the same identity
  is safe. A different event using the same ID fails.
- Inbox data belongs to the verified issuer and subject. Page, unread and mark-read
  operations include both values. The web and mobile API can share this read state.
- The default is in-app on, email off, with English as the supported locale.
  Global opt-outs apply to ordinary notifications, and per-event overrides can
  opt out of individual channels. Security alerts stay visible in-app.
- An email row records its attempt count and latest outcome. The service reserves
  attempts atomically, rechecks consent before retry, and caps submissions at three.
  An expired lease becomes unknown for manual review. Submitted means the SMTP
  server accepted the message. Recipient address lookup belongs to the worker and
  uses an authorized source. The database stores no recipient address, credentials,
  tokens, NIC, full IP, raw SMTP error or arbitrary user-entered message content.
- Keep inbox rows and their delivery records for 90 days as the proposed operational
  default, subject to the team's retention approval. The database owner applies the
  approved cutoff. Review pending and unknown deliveries before expiring them.
  Deleting an inbox row also deletes its delivery rows. For account erasure,
  stop new events for that account first, then delete the inbox and preference
  rows for the verified issuer and subject in one owner transaction.
- Deduplication records contain a fingerprint and event metadata. Keep them
  through the maximum RabbitMQ and auth-outbox replay window. Only prune records
  without dependent inbox rows after the team establishes a safe replay cutoff.

## Backup and restore

Include this database in GA-210's nightly encrypted PostgreSQL backups with seven
days of retention. Use a custom-format `pg_dump`. Retain bootstrap role definitions
through deployment configuration and restore into a newly provisioned database
with the same role names. Keep a separate protected copy of the backup.
Check the migration ledger, then verify owner-scoped history and read state,
preferences, deduplication records and delivery status. Account deletions take
effect on restored copies when the approved deletion record is reapplied.

The disposable integration fixture takes and restores a custom-format dump and
checks these records. Run from the repository root.

```powershell
docker build --target checks -t govai-notification-checks:local `
  -f backend/services/notification-service/Dockerfile backend
.\backend\services\notification-service\scripts\test-postgres.ps1
```
