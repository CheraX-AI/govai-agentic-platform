package config

import (
	"testing"
	"time"
)

func TestWebChatConfiguration(t *testing.T) {
	t.Setenv("WEB_CHAT_TIMEOUT", "31s")
	if _, e := LoadWebChat(); e == nil {
		t.Fatal("timeout exceeds route budget")
	}

	t.Setenv("WEB_CHAT_TIMEOUT", "")
	t.Setenv("WEB_CHAT_CORE_URL", "https://localhost:5002/api/chat/message")
	c, e := LoadWebChat()
	if e != nil || c.Timeout != 30*time.Second {
		t.Fatal("valid config rejected")
	}
}
