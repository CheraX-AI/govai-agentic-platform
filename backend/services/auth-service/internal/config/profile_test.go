package config

import "testing"

func TestProfileConfiguration(t *testing.T) {
	issuer := "https://issuer.test/realms/govai"
	web := Web{}
	web.Provider.Issuer = issuer
	if err := CheckProfile(Authorization{Issuer: issuer}, web); err == nil {
		t.Fatal("profile accepted without storage and HTTPS")
	}
	for _, name := range []string{"DATABASE_URL", "API_TLS_CERT_FILE", "API_TLS_KEY_FILE"} {
		t.Setenv(name, "synthetic")
	}
	if err := CheckProfile(Authorization{Issuer: issuer}, web); err != nil {
		t.Fatal("valid profile configuration rejected")
	}
	if err := CheckProfile(Authorization{Issuer: "https://other.test/realms/govai"}, web); err == nil {
		t.Fatal("web/native issuer mismatch accepted")
	}
	t.Setenv("DATABASE_URL", "")
	if err := CheckProfile(Authorization{Issuer: issuer}, web); err == nil {
		t.Fatal("missing database accepted")
	}
}
