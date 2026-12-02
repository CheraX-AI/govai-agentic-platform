package config

import "testing"

func TestProcessingRequiresExplicitDependencies(t *testing.T) {
	t.Setenv("NOTIFICATION_PROCESSING_ENABLED", "false")
	t.Setenv("EMAIL_ENABLED", "true")
	if cfg, err := LoadProcessing(); err != nil || cfg.Enabled {
		t.Fatal("SMTP alone enabled consumers")
	}
	t.Setenv("NOTIFICATION_PROCESSING_ENABLED", "true")
	if _, err := LoadProcessing(); err == nil {
		t.Fatal("incomplete runtime accepted")
	}
	for name, value := range map[string]string{
		"NOTIFICATION_TRUSTED_ISSUER":   "https://identity.govai.test/realms/govai",
		"NOTIFICATION_DATABASE_ENABLED": "true", "NOTIFICATION_ENV": "development",
		"NOTIFICATION_DB_HOST":     "127.0.0.1",
		"NOTIFICATION_DB_PORT":     "5432",
		"NOTIFICATION_DB_NAME":     "govai_notifications",
		"NOTIFICATION_DB_USER":     "govai_notifications_app",
		"NOTIFICATION_DB_PASSWORD": "synthetic-password",
		"NOTIFICATION_DB_SSLMODE":  "disable",
		"EMAIL_ENABLED":            "false",
	} {
		t.Setenv(name, value)
	}
	if cfg, err := LoadProcessing(); err != nil || !cfg.Enabled || cfg.EmailEnabled {
		t.Fatal("inbox-only runtime rejected")
	}
	t.Setenv("EMAIL_ENABLED", "true")
	if _, err := LoadProcessing(); err == nil {
		t.Fatal("missing SMTP/recipient credentials accepted")
	}
}
