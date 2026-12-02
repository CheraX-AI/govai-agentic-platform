#!/bin/sh
set -eu

# Feed passwords to psql as escaped SQL literals and suppress statement output.

psql -q -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv owner_password NOTIFICATION_DB_OWNER_PASSWORD
\getenv app_password NOTIFICATION_DB_APP_PASSWORD
CREATE ROLE govai_notifications_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
    PASSWORD :'owner_password';
CREATE ROLE govai_notifications_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
    PASSWORD :'app_password';
ALTER DATABASE govai_notifications OWNER TO govai_notifications_owner;
REVOKE ALL ON DATABASE govai_notifications FROM PUBLIC;
GRANT CONNECT ON DATABASE govai_notifications TO govai_notifications_app;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO govai_notifications_app;
SQL
