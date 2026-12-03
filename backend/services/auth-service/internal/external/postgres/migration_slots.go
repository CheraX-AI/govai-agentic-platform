package postgres

import (
	"context"
	"crypto/sha256"
	"encoding/hex"

	"github.com/jackc/pgx/v5"
)

// Use Dev's canonical journal: outbox 7, checkpoints 8, details 9, expiry 10.
// Explicit owner migrations may relocate only recognized historical checksums.
// SQL, applied_at and event data remain unchanged. Runtime readiness never migrates.

func reconcileLegacyMigrationSlots(ctx context.Context, tx pgx.Tx) error {
	known := map[string]int{}
	for _, entry := range []struct {
		path string
		slot int
	}{
		{"migrations/007_notification_outbox.sql", 7},
		{"migrations/008_notification_checkpoints.sql", 8},
		{"migrations/007_citizen_details.sql", 9},
		{"migrations/007_registration_expiry.sql", 10},
	} {
		body, err := migrations.ReadFile(entry.path)
		if err != nil {
			return ErrStore
		}
		sum := sha256.Sum256(body)
		known[hex.EncodeToString(sum[:])] = entry.slot
	}
	type record struct {
		from, to int
		checksum string
	}
	rows, err := tx.Query(ctx, `
        SELECT version, checksum FROM public.govai_auth_migrations
        WHERE version BETWEEN 7 AND 10 ORDER BY version FOR UPDATE
    `)
	if err != nil {
		return ErrStore
	}
	var records []record
	destinations := map[int]bool{}
	for rows.Next() {
		var r record
		if rows.Scan(&r.from, &r.checksum) != nil {
			rows.Close()
			return ErrStore
		}
		r.to = known[r.checksum]
		if r.to == 0 || destinations[r.to] {
			rows.Close()
			return ErrStore
		}
		destinations[r.to] = true
		if r.from != r.to {
			records = append(records, r)
		}
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return ErrStore
	}
	if len(records) == 0 {
		return nil
	}
	var occupied bool
	if tx.QueryRow(ctx, `
        SELECT EXISTS (SELECT 1 FROM public.govai_auth_migrations
                       WHERE version IN (-1007,-1008,-1009,-1010))
    `).Scan(&occupied) != nil || occupied {
		return ErrStore
	}

	// Temporary transaction-local slots allow known collisions to swap safely.
	// Check the whole journal before moving anything; a failure rolls back all moves.

	for _, r := range records {
		tag, err := tx.Exec(ctx, `
            UPDATE public.govai_auth_migrations SET version=$2 WHERE version=$1 AND checksum=$3
        `, r.from, -1000-r.from, r.checksum)
		if err != nil || tag.RowsAffected() != 1 {
			return ErrStore
		}
	}
	for _, r := range records {
		tag, err := tx.Exec(ctx, `
            UPDATE public.govai_auth_migrations SET version=$2 WHERE version=$1 AND checksum=$3
        `, -1000-r.from, r.to, r.checksum)
		if err != nil || tag.RowsAffected() != 1 {
			return ErrStore
		}
	}
	return nil
}
