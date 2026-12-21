package pgstore

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

// ClaimNext moves the oldest due pending extraction to processing; other runners skip locked rows.
func (s *Store) ClaimNext(ctx context.Context) (profile.Job, bool, error) {
	var job profile.Job
	err := s.pool.QueryRow(ctx, `UPDATE core.document_extractions
 SET status = 'processing', claimed_at = clock_timestamp(), attempts = attempts + 1
 WHERE id = (SELECT id FROM core.document_extractions
              WHERE status = 'pending' AND next_attempt_at <= clock_timestamp()
              ORDER BY next_attempt_at FOR UPDATE SKIP LOCKED LIMIT 1)
 RETURNING id, issuer, subject, document_type, attempts`).
		Scan(&job.ID, &job.Owner.Issuer, &job.Owner.Subject, &job.DocumentType, &job.Attempts)
	if errors.Is(err, pgx.ErrNoRows) {
		return profile.Job{}, false, nil
	}
	if err != nil {
		return profile.Job{}, false, profile.ErrUnavailable
	}

	return job, true, nil
}

// LoadImages returns the sealed images of a claimed extraction, front first.
func (s *Store) LoadImages(ctx context.Context, id string) ([]profile.SealedImage, error) {
	rows, err := s.pool.Query(ctx, `SELECT side, image_ciphertext FROM core.document_images
 WHERE extraction_id = $1 ORDER BY CASE side WHEN 'front' THEN 0 ELSE 1 END`, id)
	if err != nil {
		return nil, profile.ErrUnavailable
	}
	defer rows.Close()

	var images []profile.SealedImage
	for rows.Next() {
		var image profile.SealedImage
		if err := rows.Scan(&image.Side, &image.Sealed); err != nil {
			return nil, profile.ErrUnavailable
		}

		images = append(images, image)
	}
	if rows.Err() != nil {
		return nil, profile.ErrUnavailable
	}

	return images, nil
}

// Complete stores the sealed result of a processing extraction.
func (s *Store) Complete(ctx context.Context, id string, sealedResult []byte) error {
	return s.changeProcessing(ctx, `UPDATE core.document_extractions
 SET status = 'completed', extracted_ciphertext = $2, claimed_at = NULL WHERE id = $1 AND status = 'processing'`, id, sealedResult)
}

// Retry puts a processing extraction back to pending for a later attempt.
func (s *Store) Retry(ctx context.Context, id string, next time.Time) error {
	return s.changeProcessing(ctx, `UPDATE core.document_extractions
 SET status = 'pending', claimed_at = NULL, next_attempt_at = $2 WHERE id = $1 AND status = 'processing'`, id, next)
}

// Fail marks a processing extraction failed and deletes its images.
func (s *Store) Fail(ctx context.Context, id, code string) error {
	return s.inTx(ctx, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE core.document_extractions
 SET status = 'failed', failure_code = $2, claimed_at = NULL WHERE id = $1 AND status = 'processing'`, id, code)
		if err != nil {
			return profile.ErrUnavailable
		}

		// A job that was reclaimed or finished meanwhile keeps its images
		if tag.RowsAffected() == 0 {
			return profile.ErrNotReady
		}

		return deleteImages(ctx, tx, id)
	})
}

// ReclaimStale frees extractions whose runner stopped; ones out of attempts fail.
func (s *Store) ReclaimStale(ctx context.Context, claimedBefore time.Time, maxAttempts int) (int, error) {
	count := 0
	err := s.inTx(ctx, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `UPDATE core.document_extractions
 SET status = 'failed', failure_code = $3, claimed_at = NULL
 WHERE status = 'processing' AND claimed_at < $1 AND attempts >= $2 RETURNING id`, claimedBefore, maxAttempts, timeoutFailure)
		if err != nil {
			return profile.ErrUnavailable
		}

		// Collect the rows just failed, so only their images are deleted
		var failedIDs []string
		for rows.Next() {
			var id string
			if err := rows.Scan(&id); err != nil {
				rows.Close()
				return profile.ErrUnavailable
			}

			failedIDs = append(failedIDs, id)
		}
		rows.Close()
		if rows.Err() != nil {
			return profile.ErrUnavailable
		}

		if len(failedIDs) > 0 {
			if _, err := tx.Exec(ctx, `DELETE FROM core.document_images WHERE extraction_id = ANY($1)`, failedIDs); err != nil {
				return profile.ErrUnavailable
			}
		}

		retried, err := tx.Exec(ctx, `UPDATE core.document_extractions
 SET status = 'pending', claimed_at = NULL WHERE status = 'processing' AND claimed_at < $1`, claimedBefore)
		if err != nil {
			return profile.ErrUnavailable
		}

		count = len(failedIDs) + int(retried.RowsAffected())

		return nil
	})

	return count, err
}

// ExpireOpen discards open extractions past their expiry and deletes images that are no longer needed.
func (s *Store) ExpireOpen(ctx context.Context, now time.Time) (int, error) {
	count := 0
	err := s.inTx(ctx, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE core.document_extractions
 SET status = 'discarded', extracted_ciphertext = NULL, failure_code = NULL, claimed_at = NULL
 WHERE status IN ('stored', 'pending', 'completed', 'failed') AND expires_at <= $1`, now)
		if err != nil {
			return profile.ErrUnavailable
		}

		if _, err := tx.Exec(ctx, `DELETE FROM core.document_images WHERE extraction_id IN
 (SELECT id FROM core.document_extractions WHERE status NOT IN ('stored', 'pending', 'processing', 'completed'))`); err != nil {
			return profile.ErrUnavailable
		}

		count = int(tag.RowsAffected())

		return nil
	})

	return count, err
}

func (s *Store) changeProcessing(ctx context.Context, sql string, args ...any) error {
	tag, err := s.pool.Exec(ctx, sql, args...)
	if err != nil {
		return profile.ErrUnavailable
	}
	if tag.RowsAffected() == 0 {
		return profile.ErrNotReady
	}

	return nil
}
