# Notification-service on the shared k3s cluster

Run notification-service as its own Deployment in namespace `govai`, alongside
auth/core/agent. The application, inbox API and email workers stay in
notification-service. Auth publishes events and proxies authenticated browser
requests; RabbitMQ continues buffering events. No application code merge is needed.

These files are deployment templates, not a record of the current VM state.
Replace the intentionally invalid image references before use. Integrate reviewed
copies into the deployment repository so there is one deployment source of truth.
Do not apply this entire directory: the migration Job is a separate operator step.

## Existing resources and configuration

The operator supplies the following resources in `govai` through existing secret
management. No real settings or credentials belong in this directory.

| Resource | Required contents |
| --- | --- |
| ConfigMap `govai-notification-config` | Settings in the first list below |
| ConfigMap `govai-notification-database` | Database settings in the second list |
| ConfigMap `govai-notification-trust` | Public CA bundles listed below |
| Secret `govai-notification-runtime` | Runtime secret keys listed below |
| Secret `govai-notification-migration` | Owner `NOTIFICATION_DB_PASSWORD` only |
| TLS Secret `govai-notification-tls` | `tls.crt` certificate chain and `tls.key` |

`govai-notification-config` contains non-secret settings:

- `RABBITMQ_HOST`: the selected broker's cluster-reachable DNS name.
- `NOTIFICATION_TRUSTED_ISSUER`: exact public issuer used by auth events and JWTs.
- `NOTIFICATION_TOKEN_AUDIENCE`: the audience in the existing token contract.
- `NOTIFICATION_TOKEN_CLIENTS`: comma-separated allowed token clients.
- `NOTIFICATION_AUTH_RECIPIENT_URL`: private HTTPS auth URL ending in
  `/internal/notifications/recipient`.
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, `SMTP_TLS_MODE` (`starttls` or `tls`).
- Optional tuning: `SMTP_TIMEOUT`, `NOTIFICATION_SECURITY_PREFETCH` and
  `NOTIFICATION_NORMAL_PREFETCH`.

`govai-notification-database` contains non-secret connection settings only:
`NOTIFICATION_DB_HOST`, `NOTIFICATION_DB_PORT`, `NOTIFICATION_DB_NAME` and optional
`NOTIFICATION_DB_MAX_CONNECTIONS` / `NOTIFICATION_DB_TIMEOUT`. The database name
is `govai_notifications`; the application and migration roles are fixed separately
in the manifests. Both use verified database TLS.

`govai-notification-runtime` contains only `NOTIFICATION_DB_PASSWORD` for
`govai_notifications_app`, `RABBITMQ_CONSUMER_USER`,
`RABBITMQ_CONSUMER_PASSWORD`, `NOTIFICATION_AUTH_RECIPIENT_TOKEN`,
`SMTP_USERNAME` and `SMTP_PASSWORD`. Never put the database owner's password,
Keycloak credentials or unrelated service secrets here.

`govai-notification-trust` contains public certificate bundles named
`database-ca.pem`, `rabbitmq-ca.pem`, `auth-ca.pem` and `identity-ca.pem`.
The identity bundle must trust the issuer's public signing-key endpoint, including
any applicable public roots. Every client hostname must match its certificate.
The listener certificate must include `govai-notification.govai.svc.cluster.local`
when auth uses that name. Add other SANs only for actual client names.

Application requests verify certificates. Kubernetes HTTPS health probes check
the endpoint response but do not verify the server certificate; they carry no
credentials. `/health` drives startup/liveness, while `/api/ready` checks database
schema and active consumer lanes. A dependency outage removes readiness without
using broker health as a reason to repeatedly restart an otherwise live process.

## Broker, database and auth integration

Use one agreed broker for both the auth publisher and notification consumer.
Kubernetes DNS cannot make two separate brokers share messages. If the selected
broker is Docker-hosted, the cluster must have an operator-managed reachable
endpoint with a matching certificate. `localhost` in a pod points to that pod.
These templates do not create, replace, scale or delete any broker or its data.

Reuse `infrastructure/rabbitmq/definitions.json` and the restricted-user setup
documented in `infrastructure/rabbitmq/README.md`. Required topology is vhost
`govai`; durable exchanges `notifications`, `notifications.retry`,
`notifications.dead`; queues `notifications.account.v1`,
`notifications.security.v1`, `notifications.retry.v1`,
`notifications.security.retry.v1`, `notifications.dead.v1`; and all bindings and
policies in that definitions file. Use AMQPS port 5671. Auth uses its publisher
login; notification uses the consumer/failure-report login. Keep existing broker
persistent storage, users and messages intact.

Provision the dedicated database and separate roles using the existing design in
`infrastructure/postgres/notification/README.md` and `init-roles.sh`. The bootstrap
script is for a fresh database and is not an idempotent upgrade command. The
database can share a PostgreSQL server, but remains separate from auth/Keycloak.
Its operator must supply durable storage, backups and verified server TLS. No
PostgreSQL container, PVC or existing database is recreated by these manifests.

Auth's deployment owner must configure the existing auth image with:

- `AUTH_NOTIFICATION_RABBITMQ_HOST`, `AUTH_NOTIFICATION_RABBITMQ_PORT`,
  `AUTH_NOTIFICATION_RABBITMQ_SCHEME` and `AUTH_NOTIFICATION_RABBITMQ_CA_FILE`.
- `AUTH_NOTIFICATION_ISSUER_URL` matching `NOTIFICATION_TRUSTED_ISSUER`.
- Secret-managed `AUTH_NOTIFICATION_RABBITMQ_USER`,
  `AUTH_NOTIFICATION_RABBITMQ_PASSWORD` and `AUTH_NOTIFICATION_RECIPIENT_TOKEN`.
  The recipient token must match notification's token, independently of browser
  and Keycloak credentials.
- `WEB_NOTIFICATIONS_URL` set to
  `https://govai-notification.govai.svc.cluster.local:5003/api/notifications`
  and `WEB_NOTIFICATIONS_CA_FILE` pointing to the mounted listener CA.
- Existing auth database, registration/provider and session settings remain
  required. Check the selected auth revision's configuration contract rather than
  assuming a feature flag can bypass required notification configuration.

The browser continues using the existing auth cookie/CSRF gateway. Do not expose
the notification Service or recipient endpoint through public ingress. ClusterIP
alone is not an access-control policy: the deployment owner must integrate private
network controls with existing labels, DNS and egress rules. Required paths are
auth to notification HTTPS; notification to auth HTTPS, broker AMQPS, database TLS,
issuer/JWKS HTTPS and SMTP TLS, plus DNS. Internal-access policy work remains with
its owner; these files do not alter cluster-wide restrictions.

## Build and rollout sequence

1. Select the reviewed source revision and build both images from the repository
   root. Publish them through the team's image pipeline and pin their resulting
   immutable digests in the two manifests. Configure image pull access if needed.

   ```sh
   docker build -f backend/services/notification-service/Dockerfile \
     -t govai-notification-service:reviewed backend
   docker build --target migration \
     -f backend/services/notification-service/Dockerfile \
     -t govai-notification-migrate:reviewed backend
   ```

2. Confirm namespace, connection endpoints, CA/SANs, database roles/backups and
   referenced resources with the deployment owner. Review resource requests/limits
   against cluster capacity; the values here are initial sizing, not measured load
   results. Each container requests 64Mi and limits 256Mi of ephemeral storage
   for container logs and writable-layer accounting. These are initial budgets
   to tune against observed use and node log rotation, not database storage.
   Do not start a second consumer against an existing deployment until
   the handover and shared database are agreed.

3. Back up the auth and notification databases. The auth owner must run
   `go run ./tools/db migrate-outbox` then `go run ./tools/db check-outbox`
   from `backend/services/auth-service`, in the approved tool environment with
   owner settings for migration. At this revision, the canonical auth ledger uses
   outbox 7, checkpoints 8, citizen details 9 and registration expiry 10. The owner
   tool reconciles recognized historical checksums to those slots transactionally;
   SQL filenames alone do not define ledger numbering. Do not renumber SQL or
   manually edit the ledger. Confirm the registration baseline already exists;
   follow the auth owner's baseline/details/expiry rollout for that environment.

4. Validate the rendered manifests against the actual cluster without applying:

   ```sh
   kubectl apply --dry-run=server -f infrastructure/kubernetes/notification-migrate.yaml
   kubectl apply --dry-run=server -f infrastructure/kubernetes/notification.yaml
   ```

5. Run the migration Job explicitly, then wait for success before the runtime:

   ```sh
   kubectl apply -f infrastructure/kubernetes/notification-migrate.yaml
   kubectl -n govai wait --for=condition=complete \
     job/govai-notification-migrate --timeout=120s
   kubectl -n govai logs job/govai-notification-migrate
   ```

   The migration image runs `/notification-migrate`. It applies embedded files
   `001_notifications.sql`, `002_email_worker.sql`, `003_email_dead_letters.sql`
   in order under one transaction and advisory lock, verifying stored checksums.
   It does not create the database or roles. A failed wait is a stop condition:
   inspect the Job status and fix the cause before proceeding. For later releases,
   use a new release-specific Job name and preserve previous results; completed
   Jobs do not rerun when reapplied and their pod templates are immutable.

6. Apply only the runtime file and verify rollout/readiness:

   ```sh
   kubectl apply -f infrastructure/kubernetes/notification.yaml
   kubectl -n govai rollout status deployment/govai-notification --timeout=300s
   kubectl -n govai get pods -l app.kubernetes.io/name=govai-notification
   kubectl -n govai logs deployment/govai-notification --tail=100
   ```

7. Coordinate the auth configuration rollout separately with its owner. Use a
   dedicated verified test account; verify browser list/unread/read/preferences,
   enable email for that account, then generate a fresh login/account event.
   Trace its event ID from auth outbox through the chosen broker to the inbox and
   SMTP capture. Verify replay does not create a second inbox row/email intent.
   Mailtrap sandbox captures mail there; real-inbox delivery needs a live sender.
   Readiness alone does not establish SMTP or real-account acceptance.

## Recovery and handoff

Keep the previous image digest and deployment configuration. An image rollback
does not undo database migrations or email delivery. There are no automatic down
migrations here. Verify old-image schema compatibility before rollback; otherwise
stop the affected rollout and involve the database owner. Restoring backups can
replay broker/outbox events or lose delivery state; reconcile pending/unknown SMTP
acceptance before any resend. Preserve both brokers and all persistent data until
their owners explicitly coordinate a migration.

For an environment/configuration update, the operator must coordinate a rollout:
environment variables in existing pods do not refresh automatically. This template
does not add a configuration reloader or change unrelated workloads. No credentials
need to be printed for validation or handoff.

Application regression commands and connected synthetic tests are in
`backend/services/notification-service/RUNTIME.md`. Local manifest validation does
not verify actual cluster admission, certificate contents, network reachability,
image pull access or the dedicated-account flow; those remain deployment acceptance.
