// Package pgstore stores document extractions and the citizen's profile in PostgreSQL.
package pgstore

import (
	"context"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

const (
	uniqueViolation = "23505"
	openIndex       = "document_extractions_open"
	timeoutFailure  = "processing_timeout"
)

// Store implements the profile module's three store ports on a pgx pool.
type Store struct{ pool *pgxpool.Pool }

// New returns a Store on the runtime pool.
func New(pool *pgxpool.Pool) *Store { return &Store{pool: pool} }

// querier is what a pool and a transaction both offer.
type querier interface {
	Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error)
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
}

func deleteImages(ctx context.Context, db querier, id string) error {
	if _, err := db.Exec(ctx, `DELETE FROM core.document_images WHERE extraction_id = $1`, id); err != nil {
		return profile.ErrUnavailable
	}

	return nil
}

// inTx runs fn in a transaction; fn returns module errors only, and any other failure is ErrUnavailable.
func (s *Store) inTx(ctx context.Context, fn func(pgx.Tx) error) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return profile.ErrUnavailable
	}

	// A bounded rollback, so an unreachable database cannot hang it
	defer func() {
		cleanup, cancel := context.WithTimeout(context.Background(), time.Second)
		defer cancel()
		_ = tx.Rollback(cleanup)
	}()

	if err := fn(tx); err != nil {
		return err
	}
	if err := tx.Commit(ctx); err != nil {
		return profile.ErrUnavailable
	}

	return nil
}

var (
	_ profile.ExtractionStore = (*Store)(nil)
	_ profile.JobStore        = (*Store)(nil)
	_ profile.ProfileStore    = (*Store)(nil)
)
