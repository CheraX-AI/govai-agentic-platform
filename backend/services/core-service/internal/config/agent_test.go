package config

import (
	"fmt"
	"strings"
	"testing"
	"time"
)

func TestAgentConfig(t *testing.T) {
	if _, err := LoadAgent(30 * time.Second); err == nil {
		t.Fatal("missing agent config accepted")
	}

	for key, value := range map[string]string{
		"KNOWLEDGE_AGENT_URL":          "https://agent.example.test/chat",
		"KNOWLEDGE_AGENT_AUTH_MODE":    "bearer",
		"KNOWLEDGE_AGENT_BEARER_TOKEN": "synthetic-service-secret",
		"KNOWLEDGE_AGENT_TIMEOUT":      "20s",
	} {
		t.Setenv(key, value)
	}

	c, err := LoadAgent(30 * time.Second)
	if err != nil {
		t.Fatal("valid agent config rejected")
	}

	if strings.Contains(fmt.Sprintf("%+v", c), "synthetic-service-secret") {
		t.Fatal("secret leaked")
	}

	for _, tc := range []struct{ key, value string }{
		{"KNOWLEDGE_AGENT_URL", "http://127.0.0.1:8030/api/v1/chat"},
		{"KNOWLEDGE_AGENT_AUTH_MODE", ""},
		{"KNOWLEDGE_AGENT_BEARER_TOKEN", ""},
		{"KNOWLEDGE_AGENT_TIMEOUT", "31s"},
		{"KNOWLEDGE_AGENT_TIMEOUT", "0s"},
	} {
		t.Run(tc.key+tc.value, func(t *testing.T) {
			t.Setenv(tc.key, tc.value)
			if _, err := LoadAgent(30 * time.Second); err == nil {
				t.Fatal("unsafe config accepted")
			}
		})
	}
}

func TestAgentHistoryConfigReusesTheChatAgent(t *testing.T) {
	t.Setenv("KNOWLEDGE_AGENT_AUTH_MODE", "bearer")
	t.Setenv("KNOWLEDGE_AGENT_BEARER_TOKEN", "synthetic-service-secret")
	t.Setenv("KNOWLEDGE_AGENT_TIMEOUT", "20s")
	t.Setenv("KNOWLEDGE_AGENT_URL", "https://agent.example.test:8030/api/v1/chat")
	c, err := LoadAgent(30 * time.Second)
	if err != nil || c.History == nil {
		t.Fatal("history config not derived")
	}

	if c.History.URL != "https://agent.example.test:8030/api/v1/conversations" ||
		c.History.BearerToken != "synthetic-service-secret" || c.History.Timeout != 8*time.Second {
		t.Fatal("history config does not match the chat agent")
	}

	t.Setenv("KNOWLEDGE_AGENT_URL", "https://agent.example.test/chat")
	if c, err = LoadAgent(30 * time.Second); err != nil || c.History != nil {
		t.Fatal("history enabled for an unknown agent path")
	}
}

func TestExtractionURLFollowsTheChatURL(t *testing.T) {
	cases := map[string]string{
		"https://agent.example.test/api/v1/chat":           "https://agent.example.test/api/v1/extractions",
		"https://agent.example.test/base/api/v1/chat":      "https://agent.example.test/base/api/v1/extractions",
		"https://agent.example.test/api/chat":              "",
		"https://agent.example.test/api/v1/chat?x=1":       "",
		"http://agent.example.test/api/v1/chat":            "",
		"https://user:pass@agent.example.test/api/v1/chat": "",
	}

	for input, want := range cases {
		if got := extractionURL(input); got != want {
			t.Errorf("extractionURL(%q) = %q, want %q", input, got, want)
		}
	}
}
