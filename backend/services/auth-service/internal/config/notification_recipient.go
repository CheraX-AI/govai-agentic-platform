package config

import (
	"errors"
	"fmt"
	"io"
	"log/slog"
	"os"
)

type NotificationRecipient struct {
	Enabled bool
	Token   string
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

// A new, independent service token authorizes the endpoint; it is not a Keycloak secret.

func LoadNotificationRecipient() (NotificationRecipient, error) {
	switch os.Getenv("AUTH_NOTIFICATION_RECIPIENT_ENABLED") {
	case "", "false":
		return NotificationRecipient{}, nil
	case "true":
	default:
		return NotificationRecipient{}, errors.New("invalid notification recipient configuration")
	}
	token := os.Getenv("AUTH_NOTIFICATION_RECIPIENT_TOKEN")
	if len(token) < 32 || len(token) > 256 {
		return NotificationRecipient{}, errors.New("invalid notification recipient configuration")
	}
	for _, c := range token {
		if c < 33 || c > 126 {
			return NotificationRecipient{}, errors.New(
				"invalid notification recipient configuration",
			)
		}
	}
	return NotificationRecipient{Enabled: true, Token: token}, nil
}
