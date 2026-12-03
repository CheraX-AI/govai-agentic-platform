package config

import "testing"

func TestProcessingRequiresAllDependencies(t *testing.T) {
	if _, err := LoadProcessing(); err == nil {
		t.Fatal("incomplete runtime accepted")
	}
	for name, value := range map[string]string{
		"NOTIFICATION_TRUSTED_ISSUER": "https://identity.govai.test/realms/govai",
		"NOTIFICATION_ENV":            "development",
		"NOTIFICATION_DB_HOST":        "127.0.0.1",
		"NOTIFICATION_DB_PORT":        "5432",
		"NOTIFICATION_DB_NAME":        "govai_notifications",
		"NOTIFICATION_DB_USER":        "govai_notifications_app",
		"NOTIFICATION_DB_PASSWORD":    "synthetic-password",
		"NOTIFICATION_DB_SSLMODE":     "disable",
	} {
		t.Setenv(name, value)
	}
	if _, err := LoadProcessing(); err == nil {
		t.Fatal("missing SMTP/recipient credentials accepted")
	}
}
