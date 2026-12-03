package postgres

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"strings"
	"unicode/utf8"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/inbox"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/preferences"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/notifications"
	"github.com/jackc/pgx/v5"
)

var (
	_ notifications.Store = (*Database)(nil)
	_ inbox.Store         = (*Database)(nil)
	_ preferences.Store   = (*Database)(nil)
)

// Save commits deduplication, inbox visibility and any email intent together.

func (database *Database) Save(
	ctx context.Context, notification notifications.Notification,
) (notifications.SaveResult, error) {
	event := notification.Event
	priority, err := contract.PriorityFor(event.Type)
	content := notification.Content
	if err != nil || event.Validate(event.Issuer) != nil || notification.Priority != priority ||
		content.Locale != "en" || !validText(content.Title, 256) || !validText(content.Body, 8192) {
		return 0, notifications.ErrStorage
	}
	event.OccurredAt = event.OccurredAt.UTC()
	payload, err := json.Marshal(event)
	if err != nil {
		return 0, notifications.ErrStorage
	}
	fingerprint := sha256.Sum256(payload)
	tx, err := database.pool.Begin(ctx)
	if err != nil {
		return 0, notifications.ErrStorage
	}
	defer rollbackTx(ctx, tx)

	tag, err := tx.Exec(ctx, `
		INSERT INTO public.processed_events (event_id, event_type, event_version, event_fingerprint)
		VALUES ($1, $2, $3, $4)
		ON CONFLICT (event_id) DO NOTHING
	`, event.ID, event.Type, event.Version, fingerprint[:])
	if err != nil {
		return 0, notifications.ErrStorage
	}
	if tag.RowsAffected() == 0 {
		var stored []byte
		err = tx.QueryRow(ctx, `
			SELECT event_fingerprint FROM public.processed_events WHERE event_id = $1
		`, event.ID).Scan(&stored)
		if err != nil {
			return 0, notifications.ErrStorage
		}
		if !bytes.Equal(stored, fingerprint[:]) {
			return 0, notifications.ErrConflict
		}
		if err := tx.Commit(ctx); err != nil {
			return 0, notifications.ErrStorage
		}
		return notifications.Duplicate, nil
	}

	channels, err := effectiveChannels(ctx, tx, event)
	if err != nil {
		return 0, notifications.ErrStorage
	}
	if channels.InAppEnabled || channels.EmailEnabled {
		var id string
		err = tx.QueryRow(ctx, `
			INSERT INTO public.notifications (
				owner_issuer, owner_subject, event_id, event_type, priority,
				locale, title, message_body, in_app_visible
			) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
			RETURNING id
		`, event.Issuer, event.Subject, event.ID, event.Type, priority,
			content.Locale, content.Title, content.Body, channels.InAppEnabled).Scan(&id)
		if err != nil {
			return 0, notifications.ErrStorage
		}
		if channels.EmailEnabled {
			if _, err := tx.Exec(ctx, `
				INSERT INTO public.notification_deliveries (notification_id) VALUES ($1)
			`, id); err != nil {
				return 0, notifications.ErrStorage
			}
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return 0, notifications.ErrStorage
	}
	return notifications.Saved, nil
}

func validText(s string, limit int) bool {
	return len(s) <= limit && utf8.ValidString(s) && strings.TrimSpace(s) != "" &&
		!strings.ContainsRune(s, 0)
}

func effectiveChannels(
	ctx context.Context, tx pgx.Tx, event contract.Event,
) (preferences.Channels, error) {
	channels := preferences.Channels{InAppEnabled: true}
	err := tx.QueryRow(ctx, `
		SELECT in_app_enabled AND
		       COALESCE((event_preferences->$3->>'in_app_enabled')::boolean, true),
		       email_enabled AND COALESCE((event_preferences->$3->>'email_enabled')::boolean, true)
		FROM public.notification_preferences WHERE owner_issuer = $1 AND owner_subject = $2
	`, event.Issuer, event.Subject, event.Type).Scan(&channels.InAppEnabled, &channels.EmailEnabled)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return preferences.Channels{}, err
	}
	return channels.Effective(event.Type)
}

func (database *Database) Get(
	ctx context.Context,
	owner inbox.Owner,
) (preferences.Channels, error) {
	channels := preferences.Channels{InAppEnabled: true}
	err := database.pool.QueryRow(ctx, `
		SELECT in_app_enabled, email_enabled FROM public.notification_preferences
		WHERE owner_issuer = $1 AND owner_subject = $2
	`, owner.Issuer, owner.Subject).Scan(&channels.InAppEnabled, &channels.EmailEnabled)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return preferences.Channels{}, preferences.ErrUnavailable
	}
	return channels, nil
}

func (database *Database) Replace(
	ctx context.Context, owner inbox.Owner, channels preferences.Channels,
) error {
	_, err := database.pool.Exec(ctx, `
		INSERT INTO public.notification_preferences (
		    owner_issuer, owner_subject, in_app_enabled, email_enabled
		)
		VALUES ($1, $2, $3, $4)
		ON CONFLICT (owner_issuer, owner_subject) DO UPDATE
		SET in_app_enabled = excluded.in_app_enabled, email_enabled = excluded.email_enabled,
		    updated_at = GREATEST(clock_timestamp(), notification_preferences.updated_at)
	`, owner.Issuer, owner.Subject, channels.InAppEnabled, channels.EmailEnabled)
	if err != nil {
		return preferences.ErrUnavailable
	}
	return nil
}
