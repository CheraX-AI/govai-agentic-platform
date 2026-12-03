package postgres

import (
	"context"
	"errors"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/delivery"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/emailworker"
	"github.com/jackc/pgx/v5"
)

var ErrReservation = errors.New("notification delivery reservation invalid or stale")

type EmailReservation = emailworker.Reservation

var _ emailworker.Store = (*Database)(nil)

// ReserveEmail claims the next due delivery for one priority and rechecks opt-in.
// The worker must resolve the current verified recipient and send within the lease.

func (database *Database) ReserveEmail(
	ctx context.Context, priority contract.Priority, lease time.Duration,
) (*EmailReservation, error) {
	if (priority != contract.High && priority != contract.Normal) ||
		lease < time.Second || lease > 5*time.Minute {
		return nil, ErrReservation
	}
	var result EmailReservation
	err := database.pool.QueryRow(ctx, `
		WITH candidate AS (
			SELECT d.id, n.id AS notification_id, n.owner_issuer, n.owner_subject,
			       n.event_type, n.locale, n.event_id,
			       COALESCE(p.email_enabled AND
			           COALESCE((p.event_preferences->n.event_type->>'email_enabled')::boolean,
                true),
			           false)
			           AS allowed
			FROM public.notification_deliveries d
			JOIN public.notifications n ON n.id = d.notification_id
			LEFT JOIN public.notification_preferences p
			    ON p.owner_issuer = n.owner_issuer AND p.owner_subject = n.owner_subject
			WHERE d.status = 'pending' AND d.next_attempt_at <= statement_timestamp()
			  AND n.priority = $1
			ORDER BY d.next_attempt_at, d.id
			LIMIT 1 FOR UPDATE OF d SKIP LOCKED
		), reserved AS (
			UPDATE public.notification_deliveries d
			SET next_attempt_at = NULL, updated_at = GREATEST(statement_timestamp(), d.updated_at),
			    status = CASE WHEN c.allowed THEN 'pending' ELSE 'failed' END,
			    attempt_count = d.attempt_count + CASE WHEN c.allowed THEN 1 ELSE 0 END,
			    attempt_token = CASE WHEN c.allowed THEN gen_random_uuid() END,
			    lease_expires_at = CASE WHEN c.allowed
			        THEN statement_timestamp() + ($2::bigint * interval '1 millisecond') END,
			    last_error_code = CASE WHEN c.allowed THEN d.last_error_code
			        ELSE 'email_disabled' END
			FROM candidate c WHERE c.id = d.id
			RETURNING d.id, d.attempt_token, d.attempt_count, c.notification_id,
			          c.owner_issuer, c.owner_subject, c.event_type, c.locale, c.event_id, c.allowed
		)
		SELECT id, attempt_token, attempt_count, notification_id,
		       owner_issuer, owner_subject, event_type, locale, event_id
		FROM reserved WHERE allowed
	`, priority, lease.Milliseconds()).Scan(
		&result.ID, &result.Token, &result.Attempt, &result.Notification,
		&result.Owner.Issuer, &result.Owner.Subject,
		&result.EventType, &result.Locale, &result.EventID,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, ErrUnavailable
	}
	return &result, nil
}

// FinishEmail applies the existing SMTP outcome policy only to the active attempt.

func (database *Database) FinishEmail(
	ctx context.Context, reservation EmailReservation, result delivery.Result, sendErr error,
) (delivery.Decision, error) {
	decision, err := delivery.Decide(reservation.Attempt, time.Now(), result, sendErr)
	if err != nil {
		return delivery.Decision{}, err
	}
	status := string(decision.Action)
	var nextAttempt *time.Time
	var errorCode *string
	if decision.Action != delivery.Submitted {
		errorCode = &decision.Code
	}
	switch decision.Action {
	case delivery.Retry:
		status = "pending"
		nextAttempt = &decision.NextAttemptAt
	case delivery.Dead:
		status = "failed"
	case delivery.Review:
		status = "unknown"
	}
	var completed int
	err = database.pool.QueryRow(ctx, `
        WITH completed AS (
        UPDATE public.notification_deliveries
        SET status = $4, next_attempt_at = $5, last_error_code = $6,
		    submitted_at = CASE WHEN $4 = 'submitted' THEN statement_timestamp() END,
		    attempt_token = NULL, lease_expires_at = NULL,
		    updated_at = GREATEST(statement_timestamp(), updated_at)
		WHERE id = $1 AND attempt_token = $2 AND attempt_count = $3
		  AND status = 'pending' AND lease_expires_at > statement_timestamp()
        RETURNING id, status
        ), queued AS (
            INSERT INTO public.notification_dead_letters (delivery_id)
            SELECT id FROM completed WHERE status = 'failed'
            ON CONFLICT (delivery_id) DO NOTHING
        )
        SELECT count(*) FROM completed
    `, reservation.ID, reservation.Token, reservation.Attempt, status, nextAttempt, errorCode).
		Scan(&completed)
	if err != nil {
		return delivery.Decision{}, ErrUnavailable
	}
	if completed != 1 {
		return delivery.Decision{}, ErrReservation
	}
	return decision, nil
}

// ExpireEmailReservations holds interrupted attempts for investigation without resending.

func (database *Database) ExpireEmailReservations(ctx context.Context) (int64, error) {
	tag, err := database.pool.Exec(ctx, `
		UPDATE public.notification_deliveries
		SET status = 'unknown', last_error_code = 'attempt_interrupted',
		    attempt_token = NULL, lease_expires_at = NULL,
		    updated_at = GREATEST(statement_timestamp(), updated_at)
		WHERE status = 'pending' AND lease_expires_at <= statement_timestamp()
	`)
	if err != nil {
		return 0, ErrUnavailable
	}
	return tag.RowsAffected(), nil
}
