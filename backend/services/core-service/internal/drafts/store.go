package drafts

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

const uniqueViolation = "23505"

// PgStore implements Store on a pgx pool.
type PgStore struct{ pool *pgxpool.Pool }

// NewStore returns a store on the runtime pool.
func NewStore(pool *pgxpool.Pool) *PgStore { return &PgStore{pool: pool} }

// Get reads one of the owner's drafts.
func (s *PgStore) Get(ctx context.Context, owner citizen.Owner, id string) (Sealed, error) {
	var draft Sealed
	err := s.pool.QueryRow(ctx,
		`SELECT id::text, form_id, form_version, status, values_ciphertext
		   FROM core.application_drafts WHERE issuer = $1 AND subject = $2 AND id = $3`,
		owner.Issuer, owner.Subject, id,
	).Scan(&draft.ID, &draft.FormID, &draft.FormVersion, &draft.Status, &draft.Values)
	if errors.Is(err, pgx.ErrNoRows) {
		return Sealed{}, ErrNotFound
	}

	if err != nil {
		return Sealed{}, ErrUnavailable
	}

	return draft, nil
}

// List reads summaries of the owner's 50 most recently updated drafts.
func (s *PgStore) List(ctx context.Context, owner citizen.Owner) ([]Summary, error) {
	rows, err := s.pool.Query(ctx,
		`SELECT id::text, form_id, form_version, status, updated_at
		   FROM core.application_drafts WHERE issuer = $1 AND subject = $2
		  ORDER BY updated_at DESC, id LIMIT 50`,
		owner.Issuer, owner.Subject,
	)
	if err != nil {
		return nil, ErrUnavailable
	}
	defer rows.Close()

	summaries := []Summary{}
	for rows.Next() {
		var summary Summary
		if err := rows.Scan(&summary.ID, &summary.FormID, &summary.FormVersion, &summary.Status, &summary.UpdatedAt); err != nil {
			return nil, ErrUnavailable
		}

		summaries = append(summaries, summary)
	}

	if rows.Err() != nil {
		return nil, ErrUnavailable
	}

	return summaries, nil
}

// FindByForm returns the ID of the owner's draft for a form, when there is one.
func (s *PgStore) FindByForm(ctx context.Context, owner citizen.Owner, formID string) (string, bool, error) {
	var id string
	err := s.pool.QueryRow(ctx,
		`SELECT id::text FROM core.application_drafts WHERE issuer = $1 AND subject = $2 AND form_id = $3`,
		owner.Issuer, owner.Subject, formID,
	).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", false, nil
	}

	if err != nil {
		return "", false, ErrUnavailable
	}

	return id, true, nil
}

// SetStatus moves one of the owner's drafts from one status to another in a single checked update.
func (s *PgStore) SetStatus(ctx context.Context, owner citizen.Owner, id, from, to string) (bool, error) {
	tag, err := s.pool.Exec(ctx,
		`UPDATE core.application_drafts SET status = $5
		  WHERE issuer = $1 AND subject = $2 AND id = $3 AND status = $4`,
		owner.Issuer, owner.Subject, id, from, to,
	)
	if err != nil {
		return false, ErrUnavailable
	}

	return tag.RowsAffected() == 1, nil
}

// Put creates the draft, or updates it when it is the same owner's draft of the same form.
func (s *PgStore) Put(ctx context.Context, owner citizen.Owner, draft Sealed) error {
	tag, err := s.pool.Exec(ctx,
		`INSERT INTO core.application_drafts (id, issuer, subject, form_id, form_version, status, values_ciphertext)
		 VALUES ($1, $2, $3, $4, $5, $6, $7)
		 ON CONFLICT (id) DO UPDATE SET form_version = EXCLUDED.form_version, status = EXCLUDED.status,
		     values_ciphertext = EXCLUDED.values_ciphertext
		 WHERE core.application_drafts.issuer = EXCLUDED.issuer AND core.application_drafts.subject = EXCLUDED.subject
		     AND core.application_drafts.form_id = EXCLUDED.form_id`,
		draft.ID, owner.Issuer, owner.Subject, draft.FormID, draft.FormVersion, draft.Status, draft.Values,
	)
	if err != nil {
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) && pgErr.Code == uniqueViolation {
			return ErrConflict
		}

		return ErrUnavailable
	}

	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}

	return nil
}
