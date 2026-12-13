package pgstore

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

// GetProfile returns the owner's sealed profile, if there is one.
func (s *Store) GetProfile(ctx context.Context, owner citizen.Owner) (profile.SealedProfile, bool, error) {
	var sealed profile.SealedProfile
	err := s.pool.QueryRow(ctx, `SELECT details_ciphertext, revision FROM core.citizen_personal_details
 WHERE issuer = $1 AND subject = $2`, owner.Issuer, owner.Subject).Scan(&sealed.Sealed, &sealed.Revision)
	if errors.Is(err, pgx.ErrNoRows) {
		return profile.SealedProfile{}, false, nil
	}
	if err != nil {
		return profile.SealedProfile{}, false, profile.ErrUnavailable
	}

	return sealed, true, nil
}

// Confirm saves the profile at the expected revision and marks the extraction confirmed, in one transaction.
func (s *Store) Confirm(ctx context.Context, owner citizen.Owner, id string, expectedRevision int64, sealedProfile []byte) (int64, error) {
	var revision int64
	err := s.inTx(ctx, func(tx pgx.Tx) error {
		// Lock the extraction so two confirms cannot both pass
		var status string
		err := tx.QueryRow(ctx, `SELECT status FROM core.document_extractions
 WHERE issuer = $1 AND subject = $2 AND id = $3 FOR UPDATE`, owner.Issuer, owner.Subject, id).Scan(&status)
		if errors.Is(err, pgx.ErrNoRows) {
			return profile.ErrNotFound
		}
		if err != nil {
			return profile.ErrUnavailable
		}
		if status != profile.StatusCompleted {
			return profile.ErrNotReady
		}

		if expectedRevision == 0 {
			tag, err := tx.Exec(ctx, `INSERT INTO core.citizen_personal_details (issuer, subject, details_ciphertext)
 VALUES ($1, $2, $3) ON CONFLICT (issuer, subject) DO NOTHING`, owner.Issuer, owner.Subject, sealedProfile)
			if err != nil {
				return profile.ErrUnavailable
			}
			if tag.RowsAffected() == 0 {
				return profile.ErrProfileChanged
			}

			revision = 1
		} else {
			err := tx.QueryRow(ctx, `UPDATE core.citizen_personal_details
 SET details_ciphertext = $3, revision = revision + 1
 WHERE issuer = $1 AND subject = $2 AND revision = $4 RETURNING revision`,
				owner.Issuer, owner.Subject, sealedProfile, expectedRevision).Scan(&revision)
			if errors.Is(err, pgx.ErrNoRows) {
				return profile.ErrProfileChanged
			}
			if err != nil {
				return profile.ErrUnavailable
			}
		}

		if _, err := tx.Exec(ctx, `UPDATE core.document_extractions SET status = 'confirmed', extracted_ciphertext = NULL
 WHERE issuer = $1 AND subject = $2 AND id = $3`, owner.Issuer, owner.Subject, id); err != nil {
			return profile.ErrUnavailable
		}

		return deleteImages(ctx, tx, id)
	})
	if err != nil {
		return 0, err
	}

	return revision, nil
}
