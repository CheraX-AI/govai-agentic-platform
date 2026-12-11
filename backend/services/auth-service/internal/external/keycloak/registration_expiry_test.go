package keycloak

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"testing"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/registration"
)

func TestExpiryUsesOnlyTransactionalProvider(t *testing.T) {
	for _, state := range []string{"deleted", "verified", "not_due", "unexpected", "malformed", "denied", "missing", "unavailable"} {
		t.Run(state, func(t *testing.T) {
			calls := 0
			a, _ := adapter(t, func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/realms/GovAI/protocol/openid-connect/token" {
					issueToken(w)
					return
				}
				calls++
				if r.Method != "POST" || r.URL.Path != "/realms/GovAI/govai-registration-expiry/users/subject/expire" {
					t.Error("non-transactional endpoint used")
					w.WriteHeader(500)
					return
				}
				var payload map[string]string
				if json.NewDecoder(r.Body).Decode(&payload) != nil || len(payload) != 1 || payload["operation_id"] != "operation" {
					t.Error("invalid ownership request")
				}
				switch state {
				case "denied":
					w.WriteHeader(403)
				case "missing":
					w.WriteHeader(404)
				case "unavailable":
					w.WriteHeader(503)
				case "malformed":
					fmt.Fprint(w, "invalid")
				default:
					fmt.Fprintf(w, `{"status":%q}`, state)
				}
			})
			a.cfg.ConditionalExpiry = true
			removed, err := a.DeleteUnverifiedOwned(context.Background(), "subject", "operation")
			if calls != 1 {
				t.Fatal("provider request retried")
			}
			switch state {
			case "deleted":
				if !removed || err != nil {
					t.Fatal("deletion not confirmed")
				}
			case "verified", "not_due":
				if removed || err != nil {
					t.Fatal("preserved identity removed")
				}
			default:
				if removed || err == nil {
					t.Fatal("unsafe provider result accepted")
				}
			}
		})
	}
}

func TestExpiryCapabilityAndOptIn(t *testing.T) {
	for _, valid := range []bool{false, true} {
		t.Run(fmt.Sprint(valid), func(t *testing.T) {
			calls := 0
			a, _ := adapter(t, func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/realms/GovAI/protocol/openid-connect/token" {
					issueToken(w)
					return
				}
				calls++
				if r.Method != "GET" || r.URL.Path != "/realms/GovAI/govai-registration-expiry" {
					t.Error("invalid capability request")
				}
				if valid {
					fmt.Fprint(w, `{"protocol":"govai-registration-expiry-v1","transactional":true}`)
				} else {
					fmt.Fprint(w, `{"protocol":"unknown","transactional":false}`)
				}
			})
			if removed, err := a.DeleteUnverifiedOwned(context.Background(), "subject", "operation"); removed || err == nil || calls != 0 {
				t.Fatal("default expiry was not disabled")
			}
			a.cfg.ConditionalExpiry = true
			if err := a.CheckExpirySupport(context.Background()); (err == nil) != valid {
				t.Fatal("capability validation failed")
			}
			if calls != 1 {
				t.Fatal("unexpected capability calls")
			}
			if _, err := a.DeleteUnverifiedOwned(context.Background(), "../other", "operation"); err == nil {
				t.Fatal("invalid identity accepted")
			}
		})
	}
	var _ registration.ExpiryAdmin = (*Admin)(nil)
}
