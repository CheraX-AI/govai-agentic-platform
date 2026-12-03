package config

import (
	"os"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/chat"
)

type Agent struct {
	HTTP   chat.HTTPConfig
	CAFile string
}

// LoadAgent validates the required Knowledge Agent connection.
func LoadAgent(requestTimeout time.Duration) (Agent, error) {
	timeout := 20 * time.Second
	if value := os.Getenv("KNOWLEDGE_AGENT_TIMEOUT"); value != "" {
		var err error
		timeout, err = time.ParseDuration(value)
		if err != nil {
			return Agent{}, ErrConfig
		}
	}

	if timeout < time.Second || timeout >= requestTimeout {
		return Agent{}, ErrConfig
	}

	c := Agent{
		HTTP: chat.HTTPConfig{
			URL:         os.Getenv("KNOWLEDGE_AGENT_URL"),
			AuthMode:    os.Getenv("KNOWLEDGE_AGENT_AUTH_MODE"),
			BearerToken: os.Getenv("KNOWLEDGE_AGENT_BEARER_TOKEN"),
			Timeout:     timeout,
		},
		CAFile: os.Getenv("KNOWLEDGE_AGENT_CA_FILE"),
	}
	if chat.ValidateHTTPConfig(c.HTTP) != nil {
		return Agent{}, ErrConfig
	}

	return c, nil
}
