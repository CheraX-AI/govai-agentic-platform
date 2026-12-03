package postgres

import (
	"context"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestOptionalMigrationsCoexist(t *testing.T) {
	migrations := []func(context.Context, *pgxpool.Pool) error{MigrateNotificationOutbox, MigrateCitizenDetails, MigrateRegistrationExpiry}
	for _, order := range [][]int{{0, 1, 2}, {0, 2, 1}, {1, 0, 2}, {1, 2, 0}, {2, 0, 1}, {2, 1, 0}} {
		t.Run(string(rune('A'+order[0]))+string(rune('A'+order[1]))+string(rune('A'+order[2])), func(t *testing.T) {
			runtime, _, admin := testDatabase(t)
			ctx := context.Background()
			for _, i := range order {
				if err := migrations[i](ctx, admin); err != nil {
					t.Fatal("optional migration", i, err)
				}
			}
			for _, migrate := range migrations {
				if err := migrate(ctx, admin); err != nil {
					t.Fatal("replay", err)
				}
			}
			for _, ready := range []func(context.Context, *pgxpool.Pool) error{NotificationOutboxReady, CitizenDetailsReady, RegistrationExpiryReady} {
				if err := ready(ctx, runtime.pool); err != nil {
					t.Fatal("combined runtime readiness", err)
				}
			}
		})
	}
}

func TestLegacyMigrationSevenRelocation(t *testing.T) {
	for _, slot := range []int{9, 10} {
		t.Run(string(rune('A'+slot)), func(t *testing.T) {
			_, _, admin := testDatabase(t)
			ctx := context.Background()
			migrate := MigrateCitizenDetails
			if slot == 10 {
				migrate = MigrateRegistrationExpiry
			}
			if err := migrate(ctx, admin); err != nil {
				t.Fatal(err)
			}
			// Reproduce a database created before these branches were combined.
			if _, err := admin.Exec(ctx, "UPDATE public.govai_auth_migrations SET version=7 WHERE version=$1", slot); err != nil {
				t.Fatal(err)
			}
			if err := MigrateNotificationOutbox(ctx, admin); err != nil {
				t.Fatal("legacy upgrade", err)
			}
			if err := migrate(ctx, admin); err != nil {
				t.Fatal("legacy replay", err)
			}
			var count int
			if err := admin.QueryRow(ctx, "SELECT count(*) FROM public.govai_auth_migrations WHERE version IN (7,$1)", slot).Scan(&count); err != nil || count != 2 {
				t.Fatal("lost migration records", count, err)
			}
		})
	}
}
