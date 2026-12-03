package postgres

import (
	"bytes"
	"context"
	"crypto/sha256"
	"embed"
	"errors"
	"sort"

	"github.com/jackc/pgx/v5"
)

//go:embed migrations/*.sql
var migrations embed.FS

var ErrMigration = errors.New(
	"notification database migration failed; verify schema and owner credentials",
)

// Migrate serializes operators and commits version records with their schema changes.

func (database *Database) Migrate(ctx context.Context) error {
	tx, err := database.pool.Begin(ctx)
	if err != nil {
		return ErrMigration
	}
	defer rollbackTx(ctx, tx)

	if _, err := tx.Exec(ctx, "SELECT pg_advisory_xact_lock(208, 1)"); err != nil {
		return ErrMigration
	}
	if _, err := tx.Exec(ctx, `
		CREATE TABLE IF NOT EXISTS public.notification_schema_migrations (
			filename text PRIMARY KEY,
			checksum bytea NOT NULL CHECK (octet_length(checksum) = 32),
			applied_at timestamptz NOT NULL DEFAULT now()
		)`); err != nil {
		return ErrMigration
	}
	files, err := migrations.ReadDir("migrations")
	if err != nil {
		return ErrMigration
	}
	known := make(map[string]bool, len(files))
	for _, file := range files {
		known[file.Name()] = true
	}
	rows, err := tx.Query(ctx, "SELECT filename FROM public.notification_schema_migrations")
	if err != nil {
		return ErrMigration
	}
	for rows.Next() {
		var filename string
		if rows.Scan(&filename) != nil || !known[filename] {
			rows.Close()
			return ErrMigration
		}
	}
	rows.Close()
	if rows.Err() != nil {
		return ErrMigration
	}
	sort.Slice(files, func(i, j int) bool { return files[i].Name() < files[j].Name() })
	for _, file := range files {
		name := file.Name()
		body, err := migrations.ReadFile("migrations/" + name)
		if err != nil {
			return ErrMigration
		}
		checksum := sha256.Sum256(body)
		var recorded []byte
		err = tx.QueryRow(ctx, `
			SELECT checksum FROM public.notification_schema_migrations WHERE filename = $1
		`, name).Scan(&recorded)
		switch {
		case err == nil:
			if !bytes.Equal(recorded, checksum[:]) {
				return ErrMigration
			}
		case errors.Is(err, pgx.ErrNoRows):
			if _, err := tx.Exec(ctx, string(body)); err != nil {
				return ErrMigration
			}
			if _, err := tx.Exec(ctx, `
				INSERT INTO public.notification_schema_migrations (filename, checksum)
                VALUES ($1, $2)
			`, name, checksum[:]); err != nil {
				return ErrMigration
			}
		default:
			return ErrMigration
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return ErrMigration
	}
	return nil
}
