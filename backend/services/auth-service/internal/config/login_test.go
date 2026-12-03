package config

import (
	"encoding/base64"
	"testing"
)

func TestLoginConfiguration(t *testing.T) {
	if _, e := LoadLogin(); e == nil {
		t.Fatal("missing login configuration accepted")
	}

	for k, v := range map[string]string{
		"DATABASE_URL":           "local",
		"API_TLS_CERT_FILE":      "cert",
		"API_TLS_KEY_FILE":       "key",
		"LOGIN_ISSUER_URL":       "https://identity.example.test/realms/test",
		"LOGIN_CLIENT_ID":        "mobile",
		"REGISTRATION_CLIENT_ID": "registration",
		"LOGIN_CLIENT_SECRET":    "private",
		"LOGIN_AUDIENCE":         "govai-api",
		"LOGIN_RATE_KEY":         base64.StdEncoding.EncodeToString(make([]byte, 32)),
		"REGISTRATION_RATE_KEY":  "",
	} {
		t.Setenv(k, v)
	}

	c, e := LoadLogin()
	if e != nil {
		t.Fatal(e)
	}
	if !c.Provider.EnableRefresh {
		t.Fatal("native refresh tokens are not enabled")
	}

	t.Setenv("LOGIN_CLIENT_ID", "registration")
	if _, e := LoadLogin(); e == nil {
		t.Fatal("administrative client reused")
	}
}
