package postgres

import (
	"context"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
)

// Reuse the verified-account fixture without inserting new events or altering login state.

func verifyRecipientEventBinding(t *testing.T, ctx context.Context, pool *pgxpool.Pool) {
	t.Helper()
	var id string
	if pool.QueryRow(ctx, `
SELECT event_id FROM auth.notification_outbox
WHERE issuer=$1 AND subject='email-watch-new'
AND event_type='citizen.email.verified'
`, outboxTestIssuer).
		Scan(&id) !=
		nil {
		t.Fatal("verified-account fixture event missing")
	}
	operation, found, err := NotificationRecipientOperation(
		ctx,
		pool,
		id,
		outboxTestIssuer,
		"email-watch-new",
	)
	if err != nil || !found || operation != "email-watch-new" {
		t.Fatal("committed event/account ownership lookup failed")
	}
	for _, input := range []struct{ id, issuer, subject string }{
		{id, outboxTestIssuer, "other-citizen"},
		{id, "https://other.test/realms/outbox-test", "email-watch-new"},
		{"123e4567-e89b-42d3-a456-426614174099", outboxTestIssuer, "email-watch-new"},
	} {
		_, found, err := NotificationRecipientOperation(
			ctx,
			pool,
			input.id,
			input.issuer,
			input.subject,
		)
		if err != nil || found {
			t.Fatal("unowned or nonexistent event accepted")
		}
	}
}
