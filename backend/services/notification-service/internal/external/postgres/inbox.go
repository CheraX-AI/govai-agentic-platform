package postgres

import (
	"context"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/inbox"
)

func (database *Database) List(
	ctx context.Context, owner inbox.Owner, page inbox.Page,
) (inbox.Result, error) {
	if page.Limit < 1 || page.Limit > 100 {
		return inbox.Result{}, inbox.ErrUnavailable
	}
	var before *time.Time
	var id *string
	if page.Before != nil {
		before, id = &page.Before.CreatedAt, &page.Before.ID
	}
	rows, err := database.pool.Query(ctx, `
		SELECT id, event_type, priority, locale, title, message_body, created_at, read_at
		FROM public.notifications WHERE owner_issuer = $1 AND owner_subject = $2 AND in_app_visible
		  AND ($3::timestamptz IS NULL OR (created_at, id) < ($3::timestamptz, $4::uuid))
		ORDER BY created_at DESC, id DESC
		LIMIT $5
	`, owner.Issuer, owner.Subject, before, id, page.Limit+1)
	if err != nil {
		return inbox.Result{}, inbox.ErrUnavailable
	}
	defer rows.Close()

	result := inbox.Result{Items: make([]inbox.Notification, 0, page.Limit)}
	for rows.Next() {
		var item inbox.Notification
		if err := rows.Scan(
			&item.ID, &item.EventType, &item.Priority, &item.Locale,
			&item.Title, &item.Body, &item.CreatedAt, &item.ReadAt,
		); err != nil {
			return inbox.Result{}, inbox.ErrUnavailable
		}
		result.Items = append(result.Items, item)
	}
	if rows.Err() != nil {
		return inbox.Result{}, inbox.ErrUnavailable
	}
	if len(result.Items) > page.Limit {
		result.Items = result.Items[:page.Limit]
		result.HasMore = true
	}
	return result, nil
}

func (database *Database) MarkRead(
	ctx context.Context,
	owner inbox.Owner,
	id string,
) (bool, error) {
	tag, err := database.pool.Exec(ctx, `
		UPDATE public.notifications
		SET read_at = COALESCE(read_at, GREATEST(statement_timestamp(), created_at)),
		    updated_at = CASE WHEN read_at IS NULL
		        THEN GREATEST(statement_timestamp(), updated_at) ELSE updated_at END
		WHERE owner_issuer = $1 AND owner_subject = $2 AND id = $3 AND in_app_visible
	`, owner.Issuer, owner.Subject, id)
	if err != nil {
		return false, inbox.ErrUnavailable
	}
	return tag.RowsAffected() == 1, nil
}

func (database *Database) UnreadCount(ctx context.Context, owner inbox.Owner) (int64, error) {
	var count int64
	err := database.pool.QueryRow(ctx, `
		SELECT count(*) FROM public.notifications
		WHERE owner_issuer = $1 AND owner_subject = $2 AND in_app_visible AND read_at IS NULL
	`, owner.Issuer, owner.Subject).Scan(&count)
	if err != nil {
		return 0, inbox.ErrUnavailable
	}
	return count, nil
}
