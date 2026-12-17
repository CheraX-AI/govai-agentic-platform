package agentaccess

import (
	"encoding/base64"
	"errors"
	"fmt"
	"strings"
	"testing"
)

func setAccessEnv(t *testing.T, enabled, key, token string) {
	t.Helper()
	t.Setenv("CORE_AGENT_ACCESS_ENABLED", enabled)
	t.Setenv("CORE_CITIZEN_TICKET_KEY", key)
	t.Setenv("MCP_CORE_TOKEN", token)
}

func TestAccessIsOffByDefault(t *testing.T) {
	setAccessEnv(t, "", "", "")

	cfg, err := LoadConfig()
	if err != nil || cfg.Enabled {
		t.Fatalf("expected off, got %v %v", cfg.Enabled, err)
	}
}

func TestInvalidSettingsAreRefused(t *testing.T) {
	good := base64.StdEncoding.EncodeToString(testKey(1))
	short := base64.StdEncoding.EncodeToString(make([]byte, 31))

	cases := map[string][2]string{
		"short key":     {short, testToken},
		"bad base64":    {"not base64!!", testToken},
		"short token":   {good, "short"},
		"token a space": {good, strings.Replace(testToken, "-", " ", 1)},
		"no token":      {good, ""},
	}

	for name, values := range cases {
		setAccessEnv(t, "true", values[0], values[1])

		if _, err := LoadConfig(); !errors.Is(err, ErrConfig) {
			t.Fatalf("%s: expected ErrConfig, got %v", name, err)
		}
	}
}

func TestValidSettingsEnableAccessAndStayHidden(t *testing.T) {
	good := base64.StdEncoding.EncodeToString(testKey(1))
	setAccessEnv(t, "true", good, testToken)

	cfg, err := LoadConfig()
	if err != nil || !cfg.Enabled {
		t.Fatalf("expected enabled, got %v", err)
	}

	printed := fmt.Sprint(cfg) + fmt.Sprintf("%+v %v", cfg, cfg)
	if strings.Contains(printed, testToken) || strings.Contains(printed, good) {
		t.Fatal("the config printed a secret")
	}
}
