package config

import "testing"

func TestCitizenAPIRequiresStorageAndHTTPS(t *testing.T) {
	t.Setenv("NOTIFICATION_CITIZEN_API_ENABLED", "false")
	t.Setenv("API_TLS_CERT_FILE", "")
	t.Setenv("API_TLS_KEY_FILE", "")
	if c, err := LoadCitizenAPI(false); err != nil || c.Enabled {
		t.Fatal("default changed")
	}
	t.Setenv("NOTIFICATION_CITIZEN_API_ENABLED", "true")
	if _, err := LoadCitizenAPI(true); err == nil {
		t.Fatal("plaintext API enabled")
	}
	t.Setenv("API_TLS_CERT_FILE", "synthetic-cert.pem")
	t.Setenv("API_TLS_KEY_FILE", "synthetic-key.pem")
	if _, err := LoadCitizenAPI(false); err == nil {
		t.Fatal("API without persistence")
	}
	t.Setenv("NOTIFICATION_TRUSTED_ISSUER", "https://synthetic.test/realms/govai")
	t.Setenv("NOTIFICATION_TOKEN_AUDIENCE", "govai-api")
	t.Setenv("NOTIFICATION_TOKEN_CLIENTS", "govai-web")
	if c, err := LoadCitizenAPI(true); err != nil || !c.Enabled ||
		c.Tokens.Audience != "govai-api" {
		t.Fatal("valid API configuration rejected")
	}
}
