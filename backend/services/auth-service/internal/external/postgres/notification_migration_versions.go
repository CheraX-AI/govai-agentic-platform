package postgres

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"

	"github.com/jackc/pgx/v5"
)

// Upgrade only recognized notification ledger entries under the owner's migration
// lock. SQL and stored data remain unchanged; registration-expiry version 7 is
// never overwritten. API startup/readiness do not perform this upgrade.

func upgradeNotificationMigrationVersions(ctx context.Context, tx pgx.Tx) error {
	for _, entry := range []struct {
		old, current int
		path         string
	}{
		{7, 9, notificationOutboxMigration}, {8, 10, notificationCheckpointMigration},
	} {
		body, err := migrations.ReadFile(entry.path)
		if err != nil {
			return ErrOutbox
		}
		sum := sha256.Sum256(body)
		expected := hex.EncodeToString(sum[:])
		var legacy string
		err = tx.QueryRow(
			ctx,
			"SELECT checksum FROM public.govai_auth_migrations WHERE version=$1",
			entry.old,
		).
			Scan(&legacy)
		if errors.Is(err, pgx.ErrNoRows) {
			continue
		}
		if err != nil {
			return ErrOutbox
		}
		if legacy != expected {
			continue
		}
		var canonical string
		err = tx.QueryRow(
			ctx,
			"SELECT checksum FROM public.govai_auth_migrations WHERE version=$1",
			entry.current,
		).
			Scan(&canonical)
		switch {
		case errors.Is(err, pgx.ErrNoRows):
			_, err = tx.Exec(
				ctx,
				"UPDATE public.govai_auth_migrations SET version=$2 WHERE "+
					"version=$1 AND checksum=$3",
				entry.old,
				entry.current,
				expected,
			)
		case err == nil && canonical == expected:

			// A matching canonical entry already proves the identical SQL was applied.

			_, err = tx.Exec(
				ctx,
				"DELETE FROM public.govai_auth_migrations WHERE version=$1 AND checksum=$2",
				entry.old,
				expected,
			)
		default:
			return ErrOutbox
		}
		if err != nil {
			return ErrOutbox
		}
	}
	return nil
}
