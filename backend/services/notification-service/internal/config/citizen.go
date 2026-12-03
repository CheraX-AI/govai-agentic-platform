package config

import (
	"os"
	"strings"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
)

type CitizenAPI struct {
	Tokens                   authn.Config
	CAFile, Certificate, Key string
}

// LoadCitizenAPI requires HTTPS and accepts public signing keys only (no Keycloak client secret).
func LoadCitizenAPI() (CitizenAPI, error) {
	c := CitizenAPI{
		Certificate: os.Getenv("API_TLS_CERT_FILE"), Key: os.Getenv("API_TLS_KEY_FILE"),
	}
	if c.Certificate == "" || c.Key == "" {
		return CitizenAPI{}, ErrConfig
	}
	c.Tokens = authn.Config{
		Issuer:   os.Getenv("NOTIFICATION_TRUSTED_ISSUER"),
		Audience: os.Getenv("NOTIFICATION_TOKEN_AUDIENCE"),
		Clients:  strings.Split(os.Getenv("NOTIFICATION_TOKEN_CLIENTS"), ","),
	}
	c.CAFile = os.Getenv("NOTIFICATION_TOKEN_CA_FILE")
	return c, nil
}
