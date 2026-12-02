package postgres

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
	"testing"
	"time"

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
		"UPDATE public.govai_auth_migrations SET version=9 WHERE "+
			"version=7; UPDATE public.govai_auth_migrations SET version=10 "+
			"WHERE version=8",
	); err != nil {
		t.Fatal("legacy ledger fixture failed")
	}
	if NotificationOutboxReady(ctx, app) == nil {
		t.Fatal("legacy ledger accepted before explicit owner upgrade")
	}
	if MigrateNotificationOutbox(ctx, owner) != nil || NotificationOutboxReady(ctx, app) != nil {
		t.Fatal("recognized legacy notification migrations did not upgrade")
	}
	if MigrateCitizenDetails(ctx, owner) != nil || CitizenDetailsReady(ctx, app) != nil {
		t.Fatal("citizen details cannot coexist with notification migrations")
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
		"IN (7,8,9,10)").
		Scan(&versions) !=
		nil ||
		versions != 4 {
		t.Fatal("migration version collision persists")
	}
	if NotificationOutboxReady(ctx, app) != nil || RegistrationExpiryReady(ctx, app) != nil {
		t.Fatal("combined runtime readiness failed")
	}
}

// Exercise every optional-migration order on fresh databases in the disposable cluster.

func verifyOptionalMigrationOrders(t *testing.T, ctx context.Context, owner *pgxpool.Pool) {
	t.Helper()
	steps := []func(context.Context, *pgxpool.Pool) error{
		MigrateNotificationOutbox, MigrateCitizenDetails, MigrateRegistrationExpiry,
	}
	for _, order := range [][]int{
		{
			0,
			1,
			2,
		},
		{
			0,
			2,
			1,
		},
		{
			1,
			0,
			2,
		},
		{
			1,
			2,
			0,
		},
		{
			2,
			0,
			1,
		},
		{
			2,
			1,
			0,
		},
	} {
		name := fmt.Sprintf("notification_order_%d%d%d", order[0], order[1], order[2])
		t.Run(name, func(t *testing.T) {
			quoted := pgx.Identifier{name}.Sanitize()
			if _, err := owner.Exec(ctx, "CREATE DATABASE "+quoted); err != nil {
				t.Fatal(err)
			}
			defer func() {
				cleanup, cancel := context.WithTimeout(context.Background(), 5*time.Second)
				defer cancel()
				if _, err := owner.Exec(cleanup, "DROP DATABASE "+quoted+" WITH (FORCE)"); err != nil {
					t.Error("disposable migration-order cleanup failed")
				}
			}()
			config := owner.Config().Copy()
			config.ConnConfig.Database = name
			database, err := pgxpool.NewWithConfig(ctx, config)
			if err != nil {
				t.Fatal(err)
			}
			defer database.Close()
			if Migrate(ctx, database) != nil {
				t.Fatal("baseline migration failed")
			}
			for range 2 {
				for _, i := range order {
					if err := steps[i](ctx, database); err != nil {
						t.Fatal("optional migration", i, err)
					}
				}
			}
			config = config.Copy()
			config.ConnConfig.User = "govai_auth_app"
			app, err := pgxpool.NewWithConfig(ctx, config)
			if err != nil {
				t.Fatal(err)
			}
			defer app.Close()
			if NotificationOutboxReady(ctx, app) != nil || CitizenDetailsReady(ctx, app) != nil ||
				RegistrationExpiryReady(ctx, app) != nil {
				t.Fatal("combined runtime not ready")
			}
		})
	}
}
