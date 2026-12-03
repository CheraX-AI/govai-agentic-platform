package config

import (
	"os"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/chatgateway"
)

type WebChat struct {
	Endpoint, CAFile string
	Timeout          time.Duration
}

// LoadWebChat validates the browser chat gateway to core-service.
func LoadWebChat() (WebChat, error) {
	c := WebChat{
		Endpoint: os.Getenv("WEB_CHAT_CORE_URL"),
		CAFile:   os.Getenv("WEB_CHAT_CA_FILE"),
	}
	value := os.Getenv("WEB_CHAT_TIMEOUT")
	if value == "" {
		value = "30s"
	}

	var err error
	c.Timeout, err = time.ParseDuration(value)
	if err != nil || c.Timeout < time.Second || c.Timeout > 30*time.Second {
		return WebChat{}, chatgateway.ErrUnavailable
	}

	return c, nil
}
