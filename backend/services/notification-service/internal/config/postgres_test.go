package config

import (
	"testing"
)

func TestLoadPostgres(t *testing.T) {
	t.Setenv("NOTIFICATION_ENV", "development")
	t.Setenv("NOTIFICATION_DB_HOST", "127.0.0.1")
	t.Setenv("NOTIFICATION_DB_PORT", "5432")
	t.Setenv("NOTIFICATION_DB_USER", "synthetic-user")
	t.Setenv("NOTIFICATION_DB_PASSWORD", "synthetic-password")
	t.Setenv("NOTIFICATION_DB_NAME", "govai_notifications")
	t.Setenv("NOTIFICATION_DB_SSLMODE", "disable")
	t.Setenv("NOTIFICATION_DB_CA_FILE", "")
	t.Setenv("NOTIFICATION_DB_MAX_CONNECTIONS", "4")
	t.Setenv("NOTIFICATION_DB_TIMEOUT", "1s")
	if _, err := LoadPostgres(); err != nil {
		t.Fatal("valid local database settings rejected")
	}
	for _, name := range []string{
		"NOTIFICATION_DB_PORT", "NOTIFICATION_DB_MAX_CONNECTIONS", "NOTIFICATION_DB_TIMEOUT",
	} {
		t.Run(name, func(t *testing.T) {
			t.Setenv(name, "invalid")
			if _, err := LoadPostgres(); err == nil {
				t.Fatal("invalid setting accepted")
			}
		})
	}
	t.Run("missing user", func(t *testing.T) {
		t.Setenv("NOTIFICATION_DB_USER", "")
		if _, err := LoadPostgres(); err == nil {
			t.Fatal("database without a login accepted")
		}
	})
}
