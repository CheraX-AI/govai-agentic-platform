package pgstore

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

// CreateExtraction stores the row and its sealed images in one transaction.
func (s *Store) CreateExtraction(ctx context.Context, e profile.NewExtraction) error {
	return s.inTx(ctx, func(tx pgx.Tx) error {
		status := e.Status
		if status == "" {
			status = profile.StatusPending
		}

		_, err := tx.Exec(ctx, `INSERT INTO core.document_extractions (id, issuer, subject, document_type, consent_version, expires_at, status)
 VALUES ($1, $2, $3, $4, $5, $6, $7)`, e.ID, e.Owner.Issuer, e.Owner.Subject, e.DocumentType, e.ConsentVersion, e.ExpiresAt, status)
		if err != nil {
			var pgErr *pgconn.PgError
			if errors.As(err, &pgErr) && pgErr.Code == uniqueViolation && pgErr.ConstraintName == openIndex {
				return profile.ErrExtractionOpen
			}

			return profile.ErrUnavailable
		}

		for _, image := range e.Images {
			if _, err := tx.Exec(ctx, `INSERT INTO core.document_images (extraction_id, side, image_ciphertext) VALUES ($1, $2, $3)`,
				e.ID, image.Side, image.Sealed); err != nil {
				return profile.ErrUnavailable
			}
		}

		return nil
	})
}

// GetExtraction returns one extraction of the owner.
func (s *Store) GetExtraction(ctx context.Context, owner citizen.Owner, id string) (profile.Extraction, error) {
	rows, err := s.pool.Query(ctx, extractionSelect+` WHERE issuer = $1 AND subject = $2 AND id = $3`, owner.Issuer, owner.Subject, id)
	if err != nil {
		return profile.Extraction{}, profile.ErrUnavailable
	}

	items, err := scanExtractions(rows)
	if err != nil {
		return profile.Extraction{}, err
	}
	if len(items) == 0 {
		return profile.Extraction{}, profile.ErrNotFound
	}

	return items[0], nil
}

// ListExtractions returns the owner's newest extractions first.
func (s *Store) ListExtractions(ctx context.Context, owner citizen.Owner, limit int) ([]profile.Extraction, error) {
	rows, err := s.pool.Query(ctx, extractionSelect+` WHERE issuer = $1 AND subject = $2 ORDER BY created_at DESC LIMIT $3`,
		owner.Issuer, owner.Subject, limit)
	if err != nil {
		return nil, profile.ErrUnavailable
	}

	return scanExtractions(rows)
}

// GetImage returns a sealed image while the extraction still holds images.
func (s *Store) GetImage(ctx context.Context, owner citizen.Owner, id, side string) ([]byte, error) {
	var sealed []byte
	err := s.pool.QueryRow(ctx, `SELECT i.image_ciphertext FROM core.document_images i
 JOIN core.document_extractions e ON e.id = i.extraction_id
 WHERE e.issuer = $1 AND e.subject = $2 AND e.id = $3 AND i.side = $4
   AND e.status IN ('stored', 'pending', 'processing', 'completed')`, owner.Issuer, owner.Subject, id, side).Scan(&sealed)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, profile.ErrNotFound
	}
	if err != nil {
		return nil, profile.ErrUnavailable
	}

	return sealed, nil
}

// Discard drops a stored, open or failed extraction and its images.
func (s *Store) Discard(ctx context.Context, owner citizen.Owner, id string) error {
	return s.inTx(ctx, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE core.document_extractions
 SET status = 'discarded', extracted_ciphertext = NULL, claimed_at = NULL, failure_code = NULL
 WHERE issuer = $1 AND subject = $2 AND id = $3 AND status IN ('stored', 'pending', 'completed', 'failed')`,
			owner.Issuer, owner.Subject, id)
		if err != nil {
			return profile.ErrUnavailable
		}

		if tag.RowsAffected() == 0 {
			var status string
			err := tx.QueryRow(ctx, `SELECT status FROM core.document_extractions WHERE issuer = $1 AND subject = $2 AND id = $3`,
				owner.Issuer, owner.Subject, id).Scan(&status)
			if errors.Is(err, pgx.ErrNoRows) {
				return profile.ErrNotFound
			}
			if err != nil {
				return profile.ErrUnavailable
			}

			return profile.ErrNotReady
		}

		return deleteImages(ctx, tx, id)
	})
}

// Execute moves a stored extraction to pending so the runner claims it.
func (s *Store) Execute(ctx context.Context, owner citizen.Owner, id string, expires time.Time) error {
	return s.inTx(ctx, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE core.document_extractions
 SET status = 'pending', next_attempt_at = clock_timestamp(), expires_at = GREATEST(expires_at, $4)
 WHERE issuer = $1 AND subject = $2 AND id = $3 AND status = 'stored'`, owner.Issuer, owner.Subject, id, expires)
		if err != nil {
			return profile.ErrUnavailable
		}

		if tag.RowsAffected() == 0 {
			var status string
			err := tx.QueryRow(ctx, `SELECT status FROM core.document_extractions WHERE issuer = $1 AND subject = $2 AND id = $3`,
				owner.Issuer, owner.Subject, id).Scan(&status)
			if errors.Is(err, pgx.ErrNoRows) {
				return profile.ErrNotFound
			}
			if err != nil {
				return profile.ErrUnavailable
			}

			return profile.ErrNotReady
		}

		return nil
	})
}

const extractionSelect = `SELECT id, issuer, subject, document_type, status, COALESCE(failure_code, ''), attempts,
 extracted_ciphertext, created_at, expires_at FROM core.document_extractions`

func scanExtractions(rows pgx.Rows) ([]profile.Extraction, error) {
	defer rows.Close()

	var items []profile.Extraction
	for rows.Next() {
		var item profile.Extraction
		if err := rows.Scan(&item.ID, &item.Owner.Issuer, &item.Owner.Subject, &item.DocumentType, &item.Status,
			&item.FailureCode, &item.Attempts, &item.SealedResult, &item.CreatedAt, &item.ExpiresAt); err != nil {
			return nil, profile.ErrUnavailable
		}

		items = append(items, item)
	}
	if rows.Err() != nil {
		return nil, profile.ErrUnavailable
	}

	return items, nil
}
