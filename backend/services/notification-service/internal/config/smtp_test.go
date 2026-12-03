package config

import "testing"

// TestSMTPSettings checks that email settings are required and secure.
func TestSMTPSettings(t *testing.T) {
	base := map[string]string{
		"SMTP_HOST":        "smtp.example",
		"SMTP_PORT":        "587",
		"SMTP_USERNAME":    "synthetic",
		"SMTP_PASSWORD":    "synthetic-secret",
		"SMTP_FROM":        "noreply@govai.test",
		"SMTP_TLS_MODE":    "starttls",
		"SMTP_TIMEOUT":     "10s",
		"NOTIFICATION_ENV": "production",
	}
	cases := []struct {
		name    string
		changes map[string]string
		valid   bool
	}{
		{"secure settings", nil, true},
		{"missing host", map[string]string{"SMTP_HOST": ""}, false},
		{"invalid port", map[string]string{"SMTP_PORT": "bad"}, false},
		{"invalid timeout", map[string]string{"SMTP_TIMEOUT": "forever"}, false},
		{"missing sender", map[string]string{"SMTP_FROM": ""}, false},
		{"remote plaintext", map[string]string{"SMTP_TLS_MODE": "plain"}, false},
		{"partial credentials", map[string]string{"SMTP_USERNAME": ""}, false},
	}
	for _, item := range cases {
		t.Run(item.name, func(t *testing.T) {
			for name, value := range base {
				t.Setenv(name, value)
			}
			for name, value := range item.changes {
				t.Setenv(name, value)
			}
			if _, err := LoadSMTP(); (err == nil) != item.valid {
				t.Fatal("unexpected SMTP settings validation")
			}
		})
	}
}
