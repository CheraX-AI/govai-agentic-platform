package config

import (
	"errors"
	"fmt"
	"io"
	"log/slog"
	"os"
)

type NotificationRecipient struct {
	Token string
}

func (NotificationRecipient) Format(w fmt.State, _ rune) {
	_, _ = io.WriteString(w, "[REDACTED recipient endpoint configuration]")
}
func (NotificationRecipient) LogValue() slog.Value {
	return slog.StringValue("[REDACTED recipient endpoint configuration]")
}
func (NotificationRecipient) MarshalJSON() ([]byte, error) {
	return []byte(`"[REDACTED recipient endpoint configuration]"`), nil
}

var errNotificationRecipient = errors.New("invalid notification recipient configuration")

// LoadNotificationRecipient reads the independent service token (not a Keycloak secret) for the endpoint.
func LoadNotificationRecipient() (NotificationRecipient, error) {
	token := os.Getenv("AUTH_NOTIFICATION_RECIPIENT_TOKEN")
	if len(token) < 32 || len(token) > 256 {
		return NotificationRecipient{}, errNotificationRecipient
	}
	for _, c := range token {
		if c < 33 || c > 126 {
			return NotificationRecipient{}, errNotificationRecipient
		}
	}
	return NotificationRecipient{Token: token}, nil
}
