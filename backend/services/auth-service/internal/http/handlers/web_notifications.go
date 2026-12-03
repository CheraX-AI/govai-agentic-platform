package handler

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"net/url"
	"regexp"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/websession"
	"github.com/gin-gonic/gin"
)

var notificationUUID = regexp.MustCompile(
	`^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`,
)

type NotificationForwarder interface {
	Forward(context.Context, string, NotificationRequest) ([]byte, int, error)
}

type NotificationRequest struct {
	Action string  `json:"action"`
	Cursor *string `json:"cursor,omitempty"`
	ID     *string `json:"id,omitempty"`
	Email  *bool   `json:"email_enabled,omitempty"`
	InApp  *bool   `json:"in_app_enabled,omitempty"`
}

type webNotifications struct {
	upstream NotificationForwarder
	access   accessForwarder
}

// EnableNotifications must run before serving; access tokens stay inside auth-service.

func (h *WebSessionHandler) EnableNotifications(upstream NotificationForwarder) error {
	access, ok := h.service.(accessForwarder)
	if !ok || upstream == nil {
		return websession.ErrUnavailable
	}
	h.notifications = &webNotifications{upstream, access}
	return nil
}

// Notifications uses POST and CSRF even for reads to preserve this tab's session ownership.

func (h *WebSessionHandler) Notifications(c *gin.Context) {
	if h.notifications == nil {
		c.Status(404)
		return
	}
	ctx, done, ok := h.begin(c, true)
	if !ok {
		return
	}
	defer done()
	raw, ok := webCookie(c)
	if !ok {
		webFail(c, 401, "session_rejected")
		return
	}
	tokens := c.Request.Header.Values("X-CSRF-Token")
	if len(tokens) != 1 || !validWebSecret(tokens[0]) {
		webFail(c, 403, "csrf_required")
		return
	}
	media, params, err := mime.ParseMediaType(c.GetHeader("Content-Type"))
	if err != nil || media != "application/json" || len(params) > 1 ||
		(params["charset"] != "" && params["charset"] != "utf-8") ||
		len(c.Request.Header.Values("Content-Type")) != 1 ||
		c.GetHeader("Content-Encoding") != "" || c.Request.URL.RawQuery != "" {
		webFail(c, 400, "invalid_notification_request")
		return
	}
	q, err := parseNotificationRequest(c.Request.Body)
	if err != nil {
		webFail(c, 400, "invalid_notification_request")
		return
	}
	var body []byte
	status := 0
	err = h.notifications.access.WithAccess(ctx, raw, tokens[0],
		func(ctx context.Context, access string) error {
			var err error
			body, status, err = h.notifications.upstream.Forward(ctx, access, q)
			return err
		})
	if err != nil {
		if errors.Is(err, websession.ErrDenied) {
			webFail(c, 401, "session_rejected")
		} else {
			webFail(c, 503, "notifications_unavailable")
		}
		return
	}
	if status == http.StatusNoContent {
		c.Status(status)
		return
	}
	if status != 200 {
		webFail(c, status, "notification_request_failed")
		return
	}
	c.Data(200, "application/json; charset=utf-8", body)
}

func parseNotificationRequest(reader io.Reader) (NotificationRequest, error) {
	var q NotificationRequest
	decoder := json.NewDecoder(io.LimitReader(reader, 4097))
	token, err := decoder.Token()
	if err != nil || token != json.Delim('{') {
		return q, websession.ErrUnavailable
	}
	fields := map[string]json.RawMessage{}
	for decoder.More() {
		key, err := decoder.Token()
		if err != nil {
			return q, websession.ErrUnavailable
		}
		name, ok := key.(string)
		if !ok || fields[name] != nil {
			return q, websession.ErrUnavailable
		}
		var value json.RawMessage
		if decoder.Decode(&value) != nil {
			return q, websession.ErrUnavailable
		}
		fields[name] = value
	}
	if token, err = decoder.Token(); err != nil || token != json.Delim('}') {
		return q, websession.ErrUnavailable
	}
	if decoder.Decode(new(any)) != io.EOF {
		return q, websession.ErrUnavailable
	}
	body, _ := json.Marshal(fields)
	if len(body) > 2048 || json.Unmarshal(body, &q) != nil {
		return q, websession.ErrUnavailable
	}
	allowed := map[string]bool{"action": true}
	switch q.Action {
	case "list":
		allowed["cursor"] = true
		if q.Cursor != nil && (len(*q.Cursor) > 256 || *q.Cursor == "") {
			return q, websession.ErrUnavailable
		}
	case "unread", "preferences":
	case "read":
		allowed["id"] = true
		if q.ID == nil || !notificationUUID.MatchString(*q.ID) {
			return q, websession.ErrUnavailable
		}
	case "save_preferences":
		allowed["email_enabled"], allowed["in_app_enabled"] = true, true
		if q.Email == nil || q.InApp == nil {
			return q, websession.ErrUnavailable
		}
	default:
		return q, websession.ErrUnavailable
	}
	for name := range fields {
		if !allowed[name] {
			return q, websession.ErrUnavailable
		}
	}
	return q, nil
}

func notificationPath(q NotificationRequest) (string, string, []byte) {
	switch q.Action {
	case "list":
		query := url.Values{"limit": {"20"}}
		if q.Cursor != nil {
			query.Set("cursor", *q.Cursor)
		}
		return "GET", "?" + query.Encode(), nil
	case "unread":
		return "GET", "/unread-count", nil
	case "preferences":
		return "GET", "/preferences", nil
	case "read":
		return "PATCH", "/" + *q.ID + "/read", nil
	default:
		body, _ := json.Marshal(map[string]bool{
			"email_enabled": *q.Email, "in_app_enabled": *q.InApp,
		})
		return "PUT", "/preferences", body
	}
}
