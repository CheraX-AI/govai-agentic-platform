package handler

import (
	"bytes"
	"encoding/json"
	"strings"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/websession"
)

type notificationItem struct {
	ID        string     `json:"id"`
	EventType string     `json:"event_type"`
	Priority  string     `json:"priority"`
	Locale    string     `json:"locale"`
	Title     string     `json:"title"`
	Body      string     `json:"message_body"`
	CreatedAt time.Time  `json:"created_at"`
	ReadAt    *time.Time `json:"read_at"`
}

// Re-encode only citizen fields; delivery diagnostics and owner details never pass through.

func notificationReply(action string, data []byte) ([]byte, error) {
	invalid := websession.ErrUnavailable
	decode := func(target any) error {
		decoder := json.NewDecoder(bytes.NewReader(data))
		decoder.DisallowUnknownFields()
		return decoder.Decode(target)
	}
	switch action {
	case "list":
		var page struct {
			Items []notificationItem `json:"items"`
			Next  *string            `json:"next_cursor"`
		}
		if decode(&page) != nil || page.Items == nil || len(page.Items) > 20 ||
			(page.Next != nil && (len(*page.Next) > 256 || *page.Next == "")) {
			return nil, invalid
		}
		for _, row := range page.Items {
			high := row.EventType == "citizen.login.succeeded" ||
				row.EventType == "citizen.password.changed"
			normal := row.EventType == "citizen.email.verified"
			if !notificationUUID.MatchString(row.ID) || (!high && !normal) ||
				(high && row.Priority != "high") || (normal && row.Priority != "normal") ||
				row.Locale != "en" || strings.TrimSpace(row.Title) == "" ||
				len(row.Title) > 256 || strings.TrimSpace(row.Body) == "" ||
				len(row.Body) > 8192 || row.CreatedAt.IsZero() ||
				(row.ReadAt != nil && row.ReadAt.Before(row.CreatedAt)) {
				return nil, invalid
			}
		}
		return json.Marshal(page)
	case "unread":
		var count struct {
			Count *int64 `json:"unread_count"`
		}
		if decode(&count) != nil || count.Count == nil || *count.Count < 0 {
			return nil, invalid
		}
		return json.Marshal(count)
	case "preferences", "save_preferences":
		var settings struct {
			Email    *bool  `json:"email_enabled"`
			InApp    *bool  `json:"in_app_enabled"`
			Locale   string `json:"locale"`
			Required bool   `json:"security_in_app_required"`
		}
		if decode(&settings) != nil || settings.Email == nil || settings.InApp == nil ||
			settings.Locale != "en" || !settings.Required {
			return nil, invalid
		}
		return json.Marshal(settings)
	default:
		return nil, invalid
	}
}
