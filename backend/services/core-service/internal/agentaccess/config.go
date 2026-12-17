// Package agentaccess mints and verifies citizen tickets and guards the internal API mcp-tool-service calls.
package agentaccess

import (
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"os"
)

const (
	minKeyBytes   = 32
	minTokenBytes = 32
	maxTokenBytes = 8192
)

// ErrConfig is returned for any invalid agent access setting; it never holds a value.
var ErrConfig = errors.New("invalid agent access configuration")

// Config holds the agent access settings; with Enabled false nothing else is set.
type Config struct {
	Enabled      bool
	TicketKey    []byte
	ServiceToken string
}

// Format hides the secrets when the config is printed with fmt.
func (Config) Format(output fmt.State, _ rune) {
	_, _ = io.WriteString(output, "[REDACTED]")
}

// MarshalJSON hides the secrets when the config is converted to JSON.
func (Config) MarshalJSON() ([]byte, error) {
	return []byte(`"[REDACTED]"`), nil
}

// LogValue hides the secrets when the config is written to a slog log.
func (Config) LogValue() slog.Value {
	return slog.StringValue("[REDACTED]")
}

// LoadConfig reads CORE_AGENT_ACCESS_ENABLED, CORE_CITIZEN_TICKET_KEY and MCP_CORE_TOKEN; access is off unless exactly "true".
func LoadConfig() (Config, error) {
	if os.Getenv("CORE_AGENT_ACCESS_ENABLED") != "true" {
		return Config{}, nil
	}

	key, err := base64.StdEncoding.DecodeString(os.Getenv("CORE_CITIZEN_TICKET_KEY"))
	if err != nil || len(key) < minKeyBytes {
		return Config{}, ErrConfig
	}

	token := os.Getenv("MCP_CORE_TOKEN")
	if len(token) < minTokenBytes || len(token) > maxTokenBytes {
		return Config{}, ErrConfig
	}

	for i := 0; i < len(token); i++ {
		if token[i] < 33 || token[i] > 126 {
			return Config{}, ErrConfig
		}
	}

	return Config{Enabled: true, TicketKey: key, ServiceToken: token}, nil
}
