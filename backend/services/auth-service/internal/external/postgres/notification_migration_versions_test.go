package postgres

import (
	"context"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func verifyNotificationMigrationCoexistence(
	t *testing.T,
	ctx context.Context,
	owner, app *pgxpool.Pool,
) {
	t.Helper()
	var before int
	if app.QueryRow(ctx, "SELECT count(*) FROM auth.notification_outbox").Scan(&before) != nil {
		t.Fatal("event count unavailable")
	}

	// Reproduce a database created by the earlier feature branch, preserving checksums.

	if _, err := owner.Exec(
		ctx,
		"UPDATE public.govai_auth_migrations SET version=7 WHERE "+
			"version=9; UPDATE public.govai_auth_migrations SET version=8 "+
			"WHERE version=10",
	); err != nil {
		t.Fatal("legacy ledger fixture failed")
	}
	if NotificationOutboxReady(ctx, app) == nil {
		t.Fatal("legacy ledger accepted before explicit owner upgrade")
	}
	if MigrateNotificationOutbox(ctx, owner) != nil || NotificationOutboxReady(ctx, app) != nil {
		t.Fatal("recognized legacy notification migrations did not upgrade")
	}
	if MigrateRegistrationExpiry(ctx, owner) != nil || RegistrationExpiryReady(ctx, app) != nil {
		t.Fatal("registration expiry cannot coexist with notification migrations")
	}
	for range 2 {
		if MigrateNotificationOutbox(ctx, owner) != nil ||
			MigrateRegistrationExpiry(ctx, owner) != nil {
			t.Fatal("combined migration replay failed")
		}
	}
	var after, versions int
	if app.QueryRow(ctx, "SELECT count(*) FROM auth.notification_outbox").Scan(&after) != nil ||
		after != before {
		t.Fatal("migration ledger upgrade changed event data")
	}
	if owner.QueryRow(ctx, "SELECT count(*) FROM public.govai_auth_migrations WHERE version "+
		"IN (7,9,10)").
		Scan(&versions) !=
		nil ||
		versions != 3 {
		t.Fatal("migration version collision persists")
	}
	if NotificationOutboxReady(ctx, app) != nil || RegistrationExpiryReady(ctx, app) != nil {
		t.Fatal("combined runtime readiness failed")
	}
}
