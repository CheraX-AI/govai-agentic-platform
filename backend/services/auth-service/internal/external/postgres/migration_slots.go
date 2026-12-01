package postgres

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"

	"github.com/jackc/pgx/v5"
)

// Independent branches assigned slot 7 to three optional migrations. Retain
// outbox at 7 (checkpoints at 8), details at 9 and registration expiry at 10.
// Preserve the original SQL bytes/checksums and safely relocate an already
// applied legacy entry. Call only under the shared migration transaction lock.
func reconcileLegacyMigrationSlots(ctx context.Context, tx pgx.Tx) error {
	var checksum string
	err := tx.QueryRow(ctx, "SELECT checksum FROM public.govai_auth_migrations WHERE version=7").Scan(&checksum)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil
	}
	if err != nil {
		return ErrStore
	}
	for _, migration := range []struct {
		path string
		slot int
	}{
		{"migrations/007_notification_outbox.sql", 7},
		{"migrations/007_citizen_details.sql", 9},
		{"migrations/007_registration_expiry.sql", 10},
	} {
		sql, err := migrations.ReadFile(migration.path)
		if err != nil {
			return ErrStore
		}
		sum := sha256.Sum256(sql)
		if checksum != hex.EncodeToString(sum[:]) {
			continue
		}
		if migration.slot == 7 {
			return nil
		}
		// A conflicting target entry must fail closed, never overwrite a checksum.
		_, err = tx.Exec(ctx, "UPDATE public.govai_auth_migrations SET version=$1 WHERE version=7", migration.slot)
		if err != nil {
			return ErrStore
		}
		return nil
	}
	return ErrStore
}
