package postgres

import (
	"context"
	"errors"
	"os"
	"sync"
	"testing"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/delivery"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/inbox"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/preferences"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/notifications"
)

func TestStorageIntegration(t *testing.T) {
	if os.Getenv("NOTIFICATION_TEST_APP_PASSWORD") == "" {
		t.Skip("disposable GA-208 fixture not configured")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	open := func(username, password string) *Database {
		t.Helper()
		settings := testConfig()
		settings.Username, settings.Password, settings.Timeout = username, password, 4*time.Second
		database, err := Open(ctx, settings)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(database.Close)
		return database
	}
	owner := open("govai_notifications_owner", os.Getenv("NOTIFICATION_TEST_OWNER_PASSWORD"))
	db := open("govai_notifications_app", os.Getenv("NOTIFICATION_TEST_APP_PASSWORD"))
	if err := db.Migrate(ctx); !errors.Is(err, ErrMigration) {
		t.Fatal("service account could migrate")
	}
	for range 2 {
		if err := owner.Migrate(ctx); err != nil {
			t.Fatal(err)
		}
	}
	if db.Ready(ctx) != nil {
		t.Fatal("migrated application schema not ready")
	}
	t.Run("unknown migration history fails closed", func(t *testing.T) {
		_, err := owner.pool.Exec(ctx, `
            INSERT INTO public.notification_schema_migrations (filename, checksum)
            VALUES ('999_future.sql', decode(repeat('00', 32), 'hex'))
        `)
		if err != nil {
			t.Fatal("future migration fixture failed")
		}
		defer owner.pool.Exec(context.Background(), `
            DELETE FROM public.notification_schema_migrations WHERE filename='999_future.sql'
        `)
		if !errors.Is(owner.Migrate(ctx), ErrMigration) || db.Ready(ctx) == nil {
			t.Fatal("unknown migration history was accepted")
		}
	})
	var versions int
	if err := owner.pool.QueryRow(
		ctx,
		"SELECT count(*) FROM public.notification_schema_migrations",
	).
		Scan(&versions); err != nil ||
		versions != 3 {
		t.Fatal("migration was not recorded exactly once")
	}
	if _, err := db.pool.Exec(ctx, "DELETE FROM public.notifications"); err == nil {
		t.Fatal("service account could delete notifications")
	}

	alice := inbox.Owner{Issuer: "https://auth.example.test/realms/govai", Subject: "alice"}
	other := inbox.Owner{Issuer: "https://other.example.test/realms/govai", Subject: "alice"}
	if value, err := db.Get(
		ctx,
		alice,
	); err != nil ||
		value != (preferences.Channels{InAppEnabled: true}) {
		t.Fatal("unexpected first-use defaults")
	}
	if err := db.Replace(ctx, alice, preferences.Channels{EmailEnabled: true}); err != nil {
		t.Fatal(err)
	}
	if value, err := db.Get(ctx, other); err != nil || value.EmailEnabled {
		t.Fatal("preference crossed issuer boundary")
	}
	makeEvent := func(id, kind string, recipient inbox.Owner) notifications.Notification {
		priority, _ := contract.PriorityFor(kind)
		return notifications.Notification{
			Event: contract.Event{ID: id, Type: kind, Version: 1,
				Issuer: recipient.Issuer, Subject: recipient.Subject, OccurredAt: time.Now().UTC()},
			Priority: priority,
			Content: notifications.Content{
				Title:  "Synthetic",
				Body:   "No personal data.",
				Locale: "en",
			},
		}
	}

	for _, invalid := range []string{
		`{"citizen.password.changed":"invalid"}`,
		`{"citizen.password.changed":{"email_enabled":"true"}}`,
		`{"citizen.password.changed":{"personal_email":true}}`,
		`{"unapproved.event":{"email_enabled":true}}`,
	} {
		if _, err := owner.pool.Exec(ctx, `
			UPDATE public.notification_preferences SET event_preferences = $1::jsonb
		`, invalid); err == nil {
			t.Fatal("invalid event override accepted")
		}
	}
	if _, err := owner.pool.Exec(ctx, `
		UPDATE public.notification_preferences
		SET event_preferences = '{"citizen.password.changed":{"in_app_enabled":false}}'::jsonb
	`); err != nil {
		t.Fatal("valid per-event preference rejected")
	}

	// Seed a fixture constraint to force failure after writing the deduplication row.

	if _, err := owner.pool.Exec(ctx, `
		ALTER TABLE public.notifications ADD CONSTRAINT fixture_force_rollback
            CHECK (title <> 'Force rollback')
	`); err != nil {
		t.Fatal("could not install fixture constraint")
	}
	rollback := makeEvent("00000000-0000-4000-8000-000000000004", contract.PasswordChanged, alice)
	rollback.Content.Title = "Force rollback"
	if _, err := db.Save(ctx, rollback); !errors.Is(err, notifications.ErrStorage) {
		t.Fatal("fixture did not fail the inbox write")
	}
	var retained bool
	if err := owner.pool.QueryRow(ctx, `
		SELECT EXISTS (SELECT 1 FROM public.processed_events WHERE event_id = $1)
	`, rollback.Event.ID).Scan(&retained); err != nil || retained {
		t.Fatal("failed inbox write left a deduplication marker")
	}
	if _, err := owner.pool.Exec(ctx, `
		ALTER TABLE public.notifications DROP CONSTRAINT fixture_force_rollback
	`); err != nil {
		t.Fatal("could not remove fixture constraint")
	}

	event := makeEvent("00000000-0000-4000-8000-000000000001", contract.PasswordChanged, alice)
	var group sync.WaitGroup
	outcomes := make(chan notifications.SaveResult, 6)
	for range 6 {
		group.Go(func() {
			result, err := db.Save(ctx, event)
			if err != nil {
				t.Errorf("concurrent save: %v", err)
			}
			outcomes <- result
		})
	}
	group.Wait()
	close(outcomes)
	count := 0
	for result := range outcomes {
		if result == notifications.Saved {
			count++
		} else if result != notifications.Duplicate {
			t.Fatal("unexpected concurrent result")
		}
	}
	if count != 1 {
		t.Fatalf("created %d inbox entries for one event", count)
	}
	conflicting := event
	conflicting.Event.Issuer = other.Issuer
	if _, err := db.Save(ctx, conflicting); !errors.Is(err, notifications.ErrConflict) {
		t.Fatal("conflicting event ID accepted")
	}
	second := makeEvent("00000000-0000-4000-8000-000000000002", contract.LoginSucceeded, alice)
	if _, err := db.Save(ctx, second); err != nil {
		t.Fatal(err)
	}
	normal := makeEvent("00000000-0000-4000-8000-000000000003", contract.EmailVerified, alice)
	if _, err := db.Save(ctx, normal); err != nil {
		t.Fatal(err)
	}

	first, err := db.List(ctx, alice, inbox.Page{Limit: 1})
	if err != nil || len(first.Items) != 1 || !first.HasMore {
		t.Fatalf("inbox must page mandatory security alerts: %v", err)
	}
	id := first.Items[0].ID
	cursor := &inbox.Cursor{ID: id, CreatedAt: first.Items[0].CreatedAt}
	page, err := db.List(ctx, alice, inbox.Page{Limit: 1, Before: cursor})
	if err != nil || len(page.Items) != 1 || page.HasMore || page.Items[0].ID == id {
		t.Fatal("cursor lost or repeated an item")
	}
	if found, err := db.MarkRead(ctx, other, id); found || err != nil {
		t.Fatal("another issuer could update the notification")
	}
	if unread, err := db.UnreadCount(ctx, other); err != nil || unread != 0 {
		t.Fatal("another issuer could count notifications")
	}
	var recordedReadAt time.Time
	for range 2 {
		if found, err := db.MarkRead(ctx, alice, id); !found || err != nil {
			t.Fatal("owner could not mark read")
		}
		read, err := db.List(ctx, alice, inbox.Page{Limit: 1})
		if err != nil || len(read.Items) != 1 || read.Items[0].ReadAt == nil {
			t.Fatal("read state was not persisted")
		}
		readAt := *read.Items[0].ReadAt
		if !recordedReadAt.IsZero() && !recordedReadAt.Equal(readAt) {
			t.Fatal("repeated mark read changed the original read time")
		}
		recordedReadAt = readAt
	}

	reservation, err := db.ReserveEmail(ctx, contract.High, time.Minute)
	if err != nil || reservation == nil || reservation.Attempt != 1 {
		t.Fatalf("could not reserve priority email: %v", err)
	}
	accepted := delivery.Result{Status: "submitted", Code: "smtp_accepted"}
	if _, err := db.FinishEmail(ctx, *reservation, accepted, nil); err != nil {
		t.Fatal(err)
	}
	if _, err := db.FinishEmail(ctx, *reservation, accepted, nil); !errors.Is(err, ErrReservation) {
		t.Fatalf("stale worker could change outcome: %v", err)
	}
	normalReservation, err := db.ReserveEmail(ctx, contract.Normal, time.Minute)
	if err != nil || normalReservation == nil ||
		normalReservation.EventType != contract.EmailVerified {
		t.Fatalf("email-only account event could not be reserved: %v", err)
	}
	if _, err := owner.pool.Exec(ctx, `
		UPDATE public.notification_deliveries
		SET lease_expires_at = now() - interval '1 second' WHERE id = $1
	`, normalReservation.ID); err != nil {
		t.Fatal("could not expire test lease")
	}
	if expired, err := db.ExpireEmailReservations(ctx); err != nil || expired != 1 {
		t.Fatal("interrupted attempt was not held for review")
	}
	if next, err := db.ReserveEmail(ctx, contract.Normal, time.Minute); err != nil || next != nil {
		t.Fatal("interrupted attempt was eligible for blind resend")
	}
	if unread, err := db.UnreadCount(ctx, alice); err != nil || unread != 1 {
		t.Fatalf("email changes affected read state: %d, %v", unread, err)
	}

	t.Run("terminal failure durable dispatch", func(t *testing.T) {
		failed := makeEvent("00000000-0000-4000-8000-000000000099", contract.PasswordChanged, alice)
		if _, err := db.Save(ctx, failed); err != nil {
			t.Fatal(err)
		}
		reserved, err := db.ReserveEmail(ctx, contract.High, time.Minute)
		if err != nil || reserved == nil {
			t.Fatal("failed-message fixture missing")
		}
		result := delivery.Result{Status: "failed", Code: "smtp_5xx"}
		if _, err := db.FinishEmail(ctx, *reserved, result, delivery.ErrSubmission); err != nil {
			t.Fatal(err)
		}
		first, err := db.ClaimFailure(ctx)
		if err != nil || first == nil || first.DeliveryID != reserved.ID || first.Code != "smtp_5xx" {
			t.Fatal("terminal outcome and report were not saved together")
		}
		if next, err := db.ClaimFailure(ctx); err != nil || next != nil {
			t.Fatal("concurrent dispatcher acquired active lease")
		}
		if _, err := owner.pool.Exec(ctx, `
            UPDATE public.notification_dead_letters
            SET lease_expires_at = now()-interval '1 second', next_attempt_at = now()
            WHERE delivery_id=$1`, first.DeliveryID); err != nil {
			t.Fatal(err)
		}
		second, err := db.ClaimFailure(ctx)
		if err != nil || second == nil || first.Lease == second.Lease {
			t.Fatal("no lease recovery")
		}
		if !errors.Is(db.CompleteFailure(ctx, *first), ErrReservation) {
			t.Fatal("stale completion")
		}
		if db.CompleteFailure(ctx, *second) != nil {
			t.Fatal("could not mark confirmed report")
		}
		if next, err := db.ClaimFailure(ctx); err != nil || next != nil {
			t.Fatal("report repeated")
		}
		var state string
		var attempts int
		if err := db.pool.QueryRow(ctx,
			"SELECT status, attempt_count FROM public.notification_deliveries WHERE id=$1",
			reserved.ID).Scan(&state, &attempts); err != nil || state != "failed" || attempts != 1 {
			t.Fatal("dead-letter handling changed the terminal email outcome")
		}
		// Remove only this disposable fixture to preserve the backup assertions below.
		if _, err := owner.pool.Exec(ctx,
			"DELETE FROM public.notification_dead_letters WHERE delivery_id=$1", reserved.ID,
		); err != nil {
			t.Fatal(err)
		}
		if _, err := owner.pool.Exec(ctx,
			"DELETE FROM public.notifications WHERE event_id=$1", failed.Event.ID,
		); err != nil {
			t.Fatal(err)
		}
		if _, err := owner.pool.Exec(ctx,
			"DELETE FROM public.processed_events WHERE event_id=$1", failed.Event.ID,
		); err != nil {
			t.Fatal(err)
		}
	})

	// Reconnect to check that deduplication and read state survive process restarts.

	db.Close()
	db = open("govai_notifications_app", os.Getenv("NOTIFICATION_TEST_APP_PASSWORD"))
	if result, err := db.Save(ctx, event); result != notifications.Duplicate || err != nil {
		t.Fatalf("redelivery after reconnect was not deduplicated: %v", err)
	}
	if unread, err := db.UnreadCount(ctx, alice); err != nil || unread != 1 {
		t.Fatal("read state lost after reconnect")
	}
}
