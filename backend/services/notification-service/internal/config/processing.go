package config

import (
	"os"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/delivery"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/external/postgres"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/recipient"
)

type Processing struct {
	Enabled      bool
	Issuer       string
	Database     postgres.Config
	EmailEnabled bool
	SMTP         delivery.Config
	Recipient    recipient.Config
}

// Processing remains disabled unless explicitly enabled. SMTP credentials alone
// never cause the foundation service to consume existing messages or send mail.

func LoadProcessing() (Processing, error) {
	flag := value("NOTIFICATION_PROCESSING_ENABLED", "false")
	if flag == "false" {
		return Processing{}, nil
	}
	if flag != "true" {
		return Processing{}, ErrConfig
	}
	result := Processing{Enabled: true, Issuer: os.Getenv("NOTIFICATION_TRUSTED_ISSUER")}
	if contract.ValidateIssuer(result.Issuer) != nil {
		return Processing{}, ErrConfig
	}
	settings, enabled, err := LoadPostgres()
	if err != nil || !enabled {
		return Processing{}, ErrConfig
	}
	result.Database = settings
	result.SMTP, result.EmailEnabled, err = LoadSMTP()
	if err != nil {
		return Processing{}, ErrConfig
	}
	if result.EmailEnabled {
		result.Recipient = recipient.Config{
			Issuer: result.Issuer, URL: os.Getenv("NOTIFICATION_AUTH_RECIPIENT_URL"),
			Token:  os.Getenv("NOTIFICATION_AUTH_RECIPIENT_TOKEN"),
			CAFile: os.Getenv("NOTIFICATION_AUTH_CA_FILE"), Timeout: 10 * time.Second,
		}
		resolver, err := recipient.New(result.Recipient)
		if err != nil {
			return Processing{}, ErrConfig
		}
		resolver.Close()
	}
	return result, nil
}
