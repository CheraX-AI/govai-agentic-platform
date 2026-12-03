package postgres

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// NotificationRecipientOperation reads only committed auth-owned event/profile bindings.
// Matching the event ID alone is insufficient: issuer, subject and registration must agree.

func NotificationRecipientOperation(
	ctx context.Context,
	pool *pgxpool.Pool,
	id, issuer, subject string,
) (string, bool, error) {
	if pool == nil {
		return "", false, ErrOutbox
	}
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	var operation string
	err := pool.QueryRow(ctx, `
 SELECT profile.operation_id FROM auth.notification_outbox event
 JOIN auth.citizen_profiles profile ON profile.issuer=event.issuer AND profile.subject=event.subject
 JOIN auth.registration_operations registration ON registration.operation_id=profile.operation_id
  AND registration.issuer=profile.issuer AND registration.subject=profile.subject
 WHERE event.event_id=$1 AND event.issuer=$2 AND event.subject=$3
  AND registration.phase IN ('enabled','email_sending','completed','attention')
 `, id, issuer, subject).Scan(&operation)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", false, nil
	}
	if err != nil {
		return "", false, ErrOutbox
	}
	return operation, true, nil
}
