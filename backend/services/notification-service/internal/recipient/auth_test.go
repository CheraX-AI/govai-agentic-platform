package recipient

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/inbox"
)

func TestAuthRecipientBindingAndTLS(t *testing.T) {
	const id = "123e4567-e89b-42d3-a456-426614174000"
	const token = "synthetic-service-token-32-characters-long"
	const issuer = "https://identity.test/realms/govai"
	status := 200
	email := "synthetic@govai.test"
	replySubject := "citizen-1"
	calls := 0
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		if r.Method != http.MethodPost || r.URL.Path != "/internal/notifications/recipient" ||
			r.Header.Get("Authorization") != "Bearer "+token {
			t.Error("incorrect endpoint authorization")
		}
		var request map[string]string
		if json.NewDecoder(r.Body).Decode(&request) != nil || request["event_id"] != id ||
			request["issuer"] != issuer ||
			request["subject"] != "citizen-1" {
			t.Error("incorrect owner/event request")
		}
		w.WriteHeader(status)
		if status == 200 {
			_ = json.NewEncoder(w).
				Encode(map[string]string{
					"event_id": id,
					"issuer":   issuer,
					"subject":  replySubject,
					"email":    email,
				})
		}
	}))
	defer server.Close()
	cfg := Config{
		Issuer:  issuer,
		URL:     server.URL + "/internal/notifications/recipient",
		Token:   token,
		Timeout: time.Second,
		RootCAs: server.Client().Transport.(*http.Transport).TLSClientConfig.RootCAs,
	}
	client, err := New(cfg)
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	owner := inbox.Owner{Issuer: issuer, Subject: "citizen-1"}
	address, err := client.Resolve(context.Background(), owner, id)
	if err != nil || address.Email() != email {
		t.Fatal("verified auth response rejected")
	}
	encoded, _ := json.Marshal(address)
	if strings.Contains(fmt.Sprintf("%+v %s", address, encoded), email) {
		t.Fatal("recipient exposed through formatting")
	}
	if _, err := client.Resolve(
		context.Background(),
		owner,
		"arbitrary",
	); !errors.Is(err, ErrIneligible) ||
		calls != 1 {
		t.Fatal("invalid reference reached auth")
	}
	replySubject = "other"
	if _, err := client.Resolve(context.Background(), owner, id); !errors.Is(err, ErrUnavailable) {
		t.Fatal("cross-owner response accepted")
	}
	replySubject = owner.Subject
	email = "bad@test.test\r\nBcc: another@test.test"
	if _, err := client.Resolve(context.Background(), owner, id); !errors.Is(err, ErrUnavailable) {
		t.Fatal("unsafe email accepted")
	}
	status = 404
	if _, err := client.Resolve(context.Background(), owner, id); !errors.Is(err, ErrIneligible) {
		t.Fatal("unverified/missing user not handled")
	}
	cfg.RootCAs = nil
	untrusted, _ := New(cfg)
	defer untrusted.Close()
	if _, err := untrusted.Resolve(
		context.Background(),
		owner,
		id,
	); !errors.Is(
		err,
		ErrUnavailable,
	) {
		t.Fatal("unverified TLS accepted")
	}
	for _, update := range []func(*Config){
		func(c *Config) {
			c.URL = "http://auth.test/internal/notifications/recipient"
		},
		func(c *Config) {
			c.URL = server.URL + "/public"
		},
		func(c *Config) {
			c.Token = ""
		},
	} {
		value := cfg
		update(&value)
		if cl, err := New(value); err == nil {
			cl.Close()
			t.Fatal("unsafe client settings accepted")
		}
	}
}
