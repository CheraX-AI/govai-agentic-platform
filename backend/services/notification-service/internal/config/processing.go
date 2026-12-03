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
	Issuer    string
	Database  postgres.Config
	SMTP      delivery.Config
	Recipient recipient.Config
}

// LoadProcessing validates the database, email and recipient lookup that event processing needs.
func LoadProcessing() (Processing, error) {
	result := Processing{Issuer: os.Getenv("NOTIFICATION_TRUSTED_ISSUER")}
	if contract.ValidateIssuer(result.Issuer) != nil {
		return Processing{}, ErrConfig
	}
	var err error
	if result.Database, err = LoadPostgres(); err != nil {
		return Processing{}, ErrConfig
	}
	if result.SMTP, err = LoadSMTP(); err != nil {
		return Processing{}, ErrConfig
	}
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
	return result, nil
}
