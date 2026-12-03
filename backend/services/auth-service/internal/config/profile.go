package config

import (
	"errors"
	"os"
)

var ErrProfileConfig = errors.New("invalid profile runtime configuration")

// CheckProfile requires the profile API's storage and HTTPS, and one issuer for JWT and web sessions.
func CheckProfile(auth Authorization, web Web) error {
	if os.Getenv("DATABASE_URL") == "" || os.Getenv("API_TLS_CERT_FILE") == "" || os.Getenv("API_TLS_KEY_FILE") == "" {
		return ErrProfileConfig
	}
	if auth.Issuer != web.Provider.Issuer {
		return ErrProfileConfig
	}
	return nil
}
