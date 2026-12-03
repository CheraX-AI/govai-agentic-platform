package config

import "testing"

func TestCitizenAPIRequiresHTTPS(t *testing.T) {
	t.Setenv("API_TLS_CERT_FILE", "")
	t.Setenv("API_TLS_KEY_FILE", "")
	if _, err := LoadCitizenAPI(); err == nil {
		t.Fatal("plaintext API accepted")
	}
	t.Setenv("API_TLS_CERT_FILE", "synthetic-cert.pem")
	if _, err := LoadCitizenAPI(); err == nil {
		t.Fatal("certificate without key accepted")
	}
	t.Setenv("API_TLS_KEY_FILE", "synthetic-key.pem")
	t.Setenv("NOTIFICATION_TRUSTED_ISSUER", "https://synthetic.test/realms/govai")
	t.Setenv("NOTIFICATION_TOKEN_AUDIENCE", "govai-api")
	t.Setenv("NOTIFICATION_TOKEN_CLIENTS", "govai-web")
	if c, err := LoadCitizenAPI(); err != nil || c.Tokens.Audience != "govai-api" {
		t.Fatal("valid API configuration rejected")
	}
}
