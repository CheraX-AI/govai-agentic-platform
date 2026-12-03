package postgres

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/registration"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

var _ registration.ExpiryStore = (*Store)(nil)

func (s *Store) RegistrationExpiryReady(ctx context.Context) error {
	return RegistrationExpiryReady(ctx, s.pool)
}

func (s *Store) ExpiryState(ctx context.Context, op registration.Operation) (registration.ExpiryCandidate, error) {
	var c registration.ExpiryCandidate
	var quarantined *time.Time
	err := s.pool.QueryRow(ctx, `SELECT issuer,idempotency_key::text,operation_id,deadline,quarantined_at,stage
 FROM auth.registration_expirations WHERE operation_id=$1 AND issuer=$2 AND idempotency_key=$3::uuid`, op.OperationID, op.Issuer, op.Key).
		Scan(&c.Issuer, &c.Key, &c.OperationID, &c.Deadline, &quarantined, &c.Stage)
	if err != nil {
		return c, ErrStore
	}
	if quarantined != nil {
		c.QuarantinedAt = *quarantined
	}
	return c, nil
}

// MigrateRegistrationExpiry is explicit and never runs during API startup.
func MigrateRegistrationExpiry(ctx context.Context, p *pgxpool.Pool) error {
	if p == nil {
		return ErrStore
	}
	tx, err := p.Begin(ctx)
	if err != nil {
		return ErrStore
	}
	defer rollbackRecovery(tx)
	if _, err = tx.Exec(ctx, "SELECT pg_advisory_xact_lock(71480261031)"); err != nil {
		return ErrStore
	}
	if reconcileLegacyMigrationSlots(ctx, tx) != nil {
		return ErrStore
	}
	baseline, _ := migrations.ReadFile("migrations/001_registration.sql")
	sum := sha256.Sum256(baseline)
	var old string
	if tx.QueryRow(ctx, "SELECT checksum FROM public.govai_auth_migrations WHERE version=1").Scan(&old) != nil || old != hex.EncodeToString(sum[:]) {
		return ErrStore
	}
	sql, err := migrations.ReadFile("migrations/007_registration_expiry.sql")
	if err != nil {
		return ErrStore
	}
	sum = sha256.Sum256(sql)
	checksum := hex.EncodeToString(sum[:])
	err = tx.QueryRow(ctx, "SELECT checksum FROM public.govai_auth_migrations WHERE version=10").Scan(&old)
	switch {
	case err == nil:
		if old != checksum {
			return ErrStore
		}
	case errors.Is(err, pgx.ErrNoRows):
		if _, err = tx.Exec(ctx, string(sql)); err != nil {
			return ErrStore
		}
		if _, err = tx.Exec(ctx, "INSERT INTO public.govai_auth_migrations(version,checksum) VALUES(10,$1)", checksum); err != nil {
			return ErrStore
		}
	default:
		return ErrStore
	}
	if tx.Commit(ctx) != nil {
		return ErrStore
	}
	return nil
}

func RegistrationExpiryReady(ctx context.Context, p *pgxpool.Pool) error {
	if p == nil || Ready(ctx, p) != nil {
		return ErrStore
	}
	sql, _ := migrations.ReadFile("migrations/007_registration_expiry.sql")
	sum := sha256.Sum256(sql)
	var checksum string
	if p.QueryRow(ctx, "SELECT checksum FROM public.govai_auth_migrations WHERE version=10").Scan(&checksum) != nil || checksum != hex.EncodeToString(sum[:]) {
		return ErrStore
	}
	var allowed bool
	if p.QueryRow(ctx, `SELECT has_table_privilege(current_user,'auth.registration_expirations','SELECT')
 AND NOT has_table_privilege(current_user,'auth.registration_expirations','INSERT,UPDATE,DELETE,TRUNCATE')
 AND has_function_privilege(current_user,'auth.registration_expiry_checkpoint(text,bigint,text,text)','EXECUTE')
 AND has_function_privilege(current_user,'auth.remove_expired_registration(text,bigint,text)','EXECUTE')`).Scan(&allowed) != nil || !allowed {
		return ErrStore
	}
	return nil
}

func (s *Store) ExpiryCandidates(ctx context.Context, issuer string, limit int) ([]registration.ExpiryCandidate, error) {
	if issuer == "" || limit < 1 || limit > 100 {
		return nil, ErrStore
	}
	rows, err := s.pool.Query(ctx, `SELECT e.issuer,e.idempotency_key::text,e.operation_id,e.deadline,e.quarantined_at,e.stage
 FROM auth.registration_expirations e JOIN auth.registration_operations r USING(operation_id)
 WHERE e.issuer=$1 AND e.deadline<=clock_timestamp() AND e.stage IN ('pending','quarantined','deleting')
 AND r.phase='completed' AND r.email_state='request_accepted'
 ORDER BY e.checked_at,e.operation_id LIMIT $2`, issuer, limit)
	if err != nil {
		return nil, ErrStore
	}
	defer rows.Close()
	var result []registration.ExpiryCandidate
	for rows.Next() {
		var c registration.ExpiryCandidate
		var quarantined *time.Time
		if rows.Scan(&c.Issuer, &c.Key, &c.OperationID, &c.Deadline, &quarantined, &c.Stage) != nil {
			return nil, ErrStore
		}
		if quarantined != nil {
			c.QuarantinedAt = *quarantined
		}
		result = append(result, c)
	}
	if rows.Err() != nil {
		return nil, ErrStore
	}
	return result, nil
}

func (s *Store) ExpiryCheckpoint(ctx context.Context, op registration.Operation, stage string) error {
	var ok bool
	if s.pool.QueryRow(ctx, "SELECT auth.registration_expiry_checkpoint($1,$2,$3,$4)", op.OperationID, int64(op.Revision), op.Subject, stage).Scan(&ok) != nil || !ok {
		return ErrStore
	}
	return nil
}

func (s *Store) RemoveExpiredRegistration(ctx context.Context, op registration.Operation) error {
	var ok bool
	if s.pool.QueryRow(ctx, "SELECT auth.remove_expired_registration($1,$2,$3)", op.OperationID, int64(op.Revision), op.Subject).Scan(&ok) != nil || !ok {
		return ErrStore
	}
	return nil
}
