package config

import (
	"os"
	"strconv"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/external/postgres"
)

// LoadPostgres validates the required database settings.
func LoadPostgres() (postgres.Config, error) {
	port, err := strconv.Atoi(value("NOTIFICATION_DB_PORT", "5432"))
	if err != nil {
		return postgres.Config{}, ErrConfig
	}
	limit, err := strconv.ParseInt(value("NOTIFICATION_DB_MAX_CONNECTIONS", "8"), 10, 32)
	if err != nil {
		return postgres.Config{}, ErrConfig
	}
	timeout, err := time.ParseDuration(value("NOTIFICATION_DB_TIMEOUT", "5s"))
	if err != nil {
		return postgres.Config{}, ErrConfig
	}
	settings := postgres.Config{
		Host:           value("NOTIFICATION_DB_HOST", "127.0.0.1"),
		Port:           port,
		Username:       os.Getenv("NOTIFICATION_DB_USER"),
		Password:       os.Getenv("NOTIFICATION_DB_PASSWORD"),
		Database:       value("NOTIFICATION_DB_NAME", "govai_notifications"),
		TLSMode:        value("NOTIFICATION_DB_SSLMODE", "verify-full"),
		CAFile:         os.Getenv("NOTIFICATION_DB_CA_FILE"),
		Development:    os.Getenv("NOTIFICATION_ENV") == "development",
		MaxConnections: int32(limit),
		Timeout:        timeout,
	}
	if postgres.Validate(settings) != nil {
		return postgres.Config{}, ErrConfig
	}
	return settings, nil
}
