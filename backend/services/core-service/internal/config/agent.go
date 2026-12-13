package config

import (
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/chat"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/history"
)

type Agent struct {
	HTTP   chat.HTTPConfig
	CAFile string

	// History reuses the chat agent's host and token; nil when KNOWLEDGE_AGENT_URL does not end in /api/v1/chat.
	History *history.HTTPConfig

	// ExtractionURL is the agent's extractions endpoint; empty when KNOWLEDGE_AGENT_URL does not end in /api/v1/chat.
	ExtractionURL string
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

	if historyURL, ok := history.ConversationsURL(c.HTTP.URL); ok {
		c.History = &history.HTTPConfig{
			URL:         historyURL,
			AuthMode:    c.HTTP.AuthMode,
			BearerToken: c.HTTP.BearerToken,
			Timeout:     min(timeout, history.MaxTimeout),
		}
	}

	c.ExtractionURL = extractionURL(c.HTTP.URL)

	return c, nil
}

// extractionURL turns the agent chat URL (.../api/v1/chat) into its extractions URL; empty for any other path.
func extractionURL(chatURL string) string {
	u, err := url.Parse(chatURL)
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.RawQuery != "" ||
		u.Fragment != "" || !strings.HasSuffix(u.Path, "/api/v1/chat") {
		return ""
	}

	u.Path = strings.TrimSuffix(u.Path, "/api/v1/chat") + "/api/v1/extractions"

	return u.String()
}
