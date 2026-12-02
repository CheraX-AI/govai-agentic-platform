package config

import (
	"os"
	"strings"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
)

type CitizenAPI struct {
	Enabled                  bool
	Tokens                   authn.Config
	CAFile, Certificate, Key string
}

// CitizenAPI accepts public signing keys only. No Keycloak client secret is needed.

func LoadCitizenAPI(processing bool) (CitizenAPI, error) {
	c := CitizenAPI{
		Certificate: os.Getenv("API_TLS_CERT_FILE"), Key: os.Getenv("API_TLS_KEY_FILE"),
	}
	if (c.Certificate == "") != (c.Key == "") {
		return CitizenAPI{}, ErrConfig
	}
	switch value("NOTIFICATION_CITIZEN_API_ENABLED", "false") {
	case "false":
		return c, nil
	case "true":
		c.Enabled = true
	default:
		return CitizenAPI{}, ErrConfig
	}
	if !processing || c.Certificate == "" {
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
