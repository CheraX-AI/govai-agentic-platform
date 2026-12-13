package profile

import (
	"bytes"
	"encoding/base64"
	"errors"
	"testing"
	"time"
)

func setEnv(t *testing.T, values map[string]string) {
	t.Helper()

	for _, key := range []string{
		"CORE_EXTRACTION_ENABLED", "CORE_EXTRACTION_DOCUMENT_TYPES", "CORE_EXTRACTION_CONSENT_VERSION",
		"CORE_EXTRACTION_MAX_IMAGE_BYTES", "CORE_EXTRACTION_WORKERS", "CORE_EXTRACTION_POLL_INTERVAL",
		"CORE_EXTRACTION_MAX_ATTEMPTS", "CORE_EXTRACTION_RETENTION", "CORE_EXTRACTION_AGENT_TIMEOUT",
		"CORE_FIELD_DATA_KEY", "CORE_FIELD_DATA_KEY_ID", "CORE_FIELD_OLD_DATA_KEYS",
	} {
		t.Setenv(key, "")
	}
	for key, value := range values {
		t.Setenv(key, value)
	}
}

func validEnv(changes map[string]string) map[string]string {
	env := map[string]string{
		"CORE_EXTRACTION_ENABLED":         "true",
		"CORE_EXTRACTION_DOCUMENT_TYPES":  "nic",
		"CORE_EXTRACTION_CONSENT_VERSION": "extraction-consent-v1",
		"CORE_FIELD_DATA_KEY":             base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{7}, 32)),
		"CORE_FIELD_DATA_KEY_ID":          "1",
	}
	for key, value := range changes {
		env[key] = value
	}

	return env
}

func TestDisabledIgnoresOtherKeys(t *testing.T) {
	setEnv(t, map[string]string{"CORE_EXTRACTION_ENABLED": "TRUE", "CORE_EXTRACTION_WORKERS": "99"})

	config, err := LoadConfig()
	if err != nil || config.Enabled || config.Ring != nil {
		t.Fatalf("LoadConfig() = %+v, %v", config, err)
	}
}

func TestDefaults(t *testing.T) {
	setEnv(t, validEnv(nil))

	config, err := LoadConfig()
	if err != nil {
		t.Fatal(err)
	}

	if !config.Enabled || len(config.DocumentTypes) != 1 || config.DocumentTypes[0] != DocumentNIC ||
		config.MaxImageBytes != 5<<20 || config.Workers != 1 || config.PollInterval != 2*time.Second ||
		config.MaxAttempts != 3 || config.AgentTimeout != 60*time.Second || config.Retention != 24*time.Hour || config.Ring == nil {
		t.Fatalf("unexpected defaults: %+v", config)
	}
}

func TestBounds(t *testing.T) {
	cases := []map[string]string{
		{"CORE_EXTRACTION_MAX_IMAGE_BYTES": "1048575"},
		{"CORE_EXTRACTION_MAX_IMAGE_BYTES": "6291457"},
		{"CORE_EXTRACTION_WORKERS": "0"},
		{"CORE_EXTRACTION_WORKERS": "5"},
		{"CORE_EXTRACTION_WORKERS": "01"},
		{"CORE_EXTRACTION_POLL_INTERVAL": "100ms"},
		{"CORE_EXTRACTION_POLL_INTERVAL": "31s"},
		{"CORE_EXTRACTION_MAX_ATTEMPTS": "0"},
		{"CORE_EXTRACTION_MAX_ATTEMPTS": "6"},
		{"CORE_EXTRACTION_RETENTION": "30m"},
		{"CORE_EXTRACTION_RETENTION": "169h"},
		{"CORE_EXTRACTION_RETENTION": "soon"},
		{"CORE_EXTRACTION_AGENT_TIMEOUT": "9s"},
		{"CORE_EXTRACTION_AGENT_TIMEOUT": "61s"},
	}

	for _, changes := range cases {
		setEnv(t, validEnv(changes))
		if _, err := LoadConfig(); !errors.Is(err, ErrConfig) {
			t.Errorf("%v: error = %v, want ErrConfig", changes, err)
		}
	}

	setEnv(t, validEnv(map[string]string{
		"CORE_EXTRACTION_MAX_IMAGE_BYTES": "6291456", "CORE_EXTRACTION_WORKERS": "4", "CORE_EXTRACTION_MAX_ATTEMPTS": "5",
		"CORE_EXTRACTION_POLL_INTERVAL": "500ms", "CORE_EXTRACTION_RETENTION": "168h",
	}))
	if _, err := LoadConfig(); err != nil {
		t.Errorf("upper and lower bounds must be accepted: %v", err)
	}
}

func TestBadDocumentTypeAndConsentVersion(t *testing.T) {
	for _, changes := range []map[string]string{
		{"CORE_EXTRACTION_DOCUMENT_TYPES": "passport"},
		{"CORE_EXTRACTION_DOCUMENT_TYPES": ""},
		{"CORE_EXTRACTION_DOCUMENT_TYPES": "nic,nic"},
		{"CORE_EXTRACTION_CONSENT_VERSION": "Bad Version"},
		{"CORE_EXTRACTION_CONSENT_VERSION": ""},
	} {
		setEnv(t, validEnv(changes))
		if _, err := LoadConfig(); !errors.Is(err, ErrConfig) {
			t.Errorf("%v: error = %v, want ErrConfig", changes, err)
		}
	}

	setEnv(t, validEnv(map[string]string{"CORE_EXTRACTION_DOCUMENT_TYPES": "nic, birth_certificate"}))
	if config, err := LoadConfig(); err != nil || len(config.DocumentTypes) != 2 {
		t.Errorf("two types: %+v, %v", config, err)
	}
}

func TestMissingKeyIsRejected(t *testing.T) {
	setEnv(t, validEnv(map[string]string{"CORE_FIELD_DATA_KEY": ""}))

	if _, err := LoadConfig(); !errors.Is(err, ErrConfig) {
		t.Errorf("error = %v, want ErrConfig", err)
	}
}
