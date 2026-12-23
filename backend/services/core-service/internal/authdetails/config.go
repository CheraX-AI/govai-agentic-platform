// Package authdetails reads a citizen's Profile page address and registered mobile from auth-service for the agent's profile.
package authdetails

import (
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/url"
	"os"
)

// ErrConfig is returned for any invalid setting; it never holds a value.
var ErrConfig = errors.New("invalid auth details configuration")

// Config holds the auth-service address and service token; with Enabled false nothing else is set.
type Config struct {
	Enabled bool
	URL     string
	Token   string
	CAFile  string
}

// Format hides the token when the config is printed with fmt.
func (Config) Format(output fmt.State, _ rune) { _, _ = io.WriteString(output, "[REDACTED]") }

// LogValue hides the token when the config is written to a slog log.
func (Config) LogValue() slog.Value { return slog.StringValue("[REDACTED]") }

// LoadConfig reads CORE_AUTH_DETAILS_URL, CORE_AUTH_DETAILS_TOKEN and CORE_AUTH_DETAILS_CA_FILE; an unset URL turns it off.
func LoadConfig() (Config, error) {
	address := os.Getenv("CORE_AUTH_DETAILS_URL")
	if address == "" {
		return Config{}, nil
	}

	parsed, err := url.Parse(address)
	if err != nil || parsed.Scheme != "https" || parsed.Host == "" || parsed.User != nil || parsed.RawQuery != "" || parsed.Fragment != "" {
		return Config{}, ErrConfig
	}

	token := os.Getenv("CORE_AUTH_DETAILS_TOKEN")
	if len(token) < 32 || len(token) > 256 {
		return Config{}, ErrConfig
	}

	for i := 0; i < len(token); i++ {
		if token[i] < 33 || token[i] > 126 {
			return Config{}, ErrConfig
		}
	}

	return Config{Enabled: true, URL: address, Token: token, CAFile: os.Getenv("CORE_AUTH_DETAILS_CA_FILE")}, nil
}
