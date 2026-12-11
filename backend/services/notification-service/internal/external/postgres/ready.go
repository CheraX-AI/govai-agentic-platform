package postgres

import (
	"bytes"
	"context"
	"crypto/sha256"
)

// Ready verifies the exact embedded migration set and runtime table access.
// A successful TCP connection alone does not enable consumers or report readiness.

func (database *Database) Ready(ctx context.Context) error {
	ctx, cancel := context.WithTimeout(ctx, database.timeout)
	defer cancel()
	files, err := migrations.ReadDir("migrations")
	if err != nil {
		return ErrMigration
	}
	var count int
	if database.pool.QueryRow(ctx, "SELECT count(*) FROM public.notification_schema_migrations").
		Scan(&count) !=
		nil ||
		count != len(files) {
		return ErrMigration
	}
	for _, file := range files {
		body, err := migrations.ReadFile("migrations/" + file.Name())
		if err != nil {
			return ErrMigration
		}
		checksum := sha256.Sum256(body)
		var stored []byte
		if database.pool.QueryRow(
			ctx,
			"SELECT checksum FROM public.notification_schema_migrations WHERE "+
				"filename=$1", file.Name(),
		).
			Scan(&stored) !=
			nil ||
			!bytes.Equal(stored, checksum[:]) {
			return ErrMigration
		}
	}
	for _, probe := range []string{
		"SELECT delivery_id, lease_token, published_at FROM public.notification_dead_letters LIMIT 0",
		"SELECT event_id, event_fingerprint FROM public.processed_events LIMIT 0",
		"SELECT owner_issuer, owner_subject, in_app_visible, read_at FROM " +
			"public.notifications LIMIT 0",
		"SELECT owner_issuer, owner_subject, email_enabled, " +
			"event_preferences FROM public.notification_preferences LIMIT 0",
		"SELECT status, attempt_token, lease_expires_at FROM " +
			"public.notification_deliveries LIMIT 0",
	} {
		rows, err := database.pool.Query(ctx, probe)
		if err != nil {
			return ErrUnavailable
		}
		rows.Close()
		if rows.Err() != nil {
			return ErrUnavailable
		}
	}
	return nil
}
