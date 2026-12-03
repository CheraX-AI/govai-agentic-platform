package postgres

import (
	"context"
	"errors"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/emailworker"
	"github.com/jackc/pgx/v5"
)

// ClaimFailure leases one report, so restarts and multiple instances recover safely.

func (database *Database) ClaimFailure(ctx context.Context) (*emailworker.Failure, error) {
	var f emailworker.Failure
	err := database.pool.QueryRow(ctx, `
        WITH candidate AS (
            SELECT delivery_id FROM public.notification_dead_letters
            WHERE published_at IS NULL AND next_attempt_at <= statement_timestamp()
              AND (lease_expires_at IS NULL OR lease_expires_at <= statement_timestamp())
            ORDER BY next_attempt_at, delivery_id LIMIT 1 FOR UPDATE SKIP LOCKED
        ), claimed AS (
            UPDATE public.notification_dead_letters q
            SET lease_token = gen_random_uuid(),
                lease_expires_at = statement_timestamp() + interval '30 seconds',
                next_attempt_at = statement_timestamp() + interval '30 seconds'
            FROM candidate c WHERE q.delivery_id = c.delivery_id
            RETURNING q.delivery_id, q.lease_token
        )
        SELECT c.delivery_id, c.lease_token, n.event_type, d.last_error_code, d.attempt_count
        FROM claimed c JOIN public.notification_deliveries d ON d.id = c.delivery_id
        JOIN public.notifications n ON n.id = d.notification_id
    `).Scan(&f.DeliveryID, &f.Lease, &f.EventType, &f.Code, &f.Attempts)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, ErrUnavailable
	}
	return &f, nil
}

// CompleteFailure is fenced by the active lease and runs only after broker confirmation.

func (database *Database) CompleteFailure(ctx context.Context, f emailworker.Failure) error {
	tag, err := database.pool.Exec(ctx, `
        UPDATE public.notification_dead_letters
        SET published_at = statement_timestamp(), lease_token = NULL, lease_expires_at = NULL
        WHERE delivery_id = $1 AND lease_token = $2 AND published_at IS NULL
          AND lease_expires_at > statement_timestamp()
    `, f.DeliveryID, f.Lease)
	if err != nil {
		return ErrUnavailable
	}
	if tag.RowsAffected() != 1 {
		return ErrReservation
	}
	return nil
}
