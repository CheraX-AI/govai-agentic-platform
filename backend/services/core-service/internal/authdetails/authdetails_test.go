package authdetails

import (
	"context"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

const testToken = "synthetic-details-token-0123456789abcdef"

func owner(t *testing.T) citizen.Owner {
	t.Helper()

	o, err := citizen.NewOwner("https://issuer.example.test/realms/GovAI", "citizen-a")
	if err != nil {
		t.Fatal(err)
	}

	return o
}

// fakeAuth is a TLS auth-service that records what it was sent and answers with the given status and body.
func fakeAuth(t *testing.T, status int, body string) (*Client, *map[string]string) {
	t.Helper()

	seen := map[string]string{}
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var request map[string]string
		_ = json.NewDecoder(r.Body).Decode(&request)
		seen["auth"] = r.Header.Get("Authorization")
		seen["issuer"], seen["subject"], seen["method"] = request["issuer"], request["subject"], r.Method
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(status)
		_, _ = w.Write([]byte(body))
	}))
	t.Cleanup(server.Close)

	// Trust the test server's certificate through the CA file setting
	caFile := filepath.Join(t.TempDir(), "ca.pem")
	certificate := pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: server.Certificate().Raw})
	if err := os.WriteFile(caFile, certificate, 0o600); err != nil {
		t.Fatal(err)
	}

	client, err := New(Config{Enabled: true, URL: server.URL + "/internal/v1/citizen-details", Token: testToken, CAFile: caFile})
	if err != nil {
		t.Fatal(err)
	}

	return client, &seen
}

func TestDetailsSendsTheCitizenAndToken(t *testing.T) {
	client, seen := fakeAuth(t, 200, `{"fields":{"address_line_1":"No 1, Sample Road","district":"Testville","mobile_number":"0771234567"}}`)

	fields, err := client.Details(context.Background(), owner(t))
	if err != nil || fields["district"] != "Testville" || len(fields) != 3 {
		t.Fatalf("fields %v err %v", fields, err)
	}

	if (*seen)["auth"] != "Bearer "+testToken || (*seen)["subject"] != "citizen-a" || (*seen)["method"] != "POST" {
		t.Fatalf("auth saw %v", *seen)
	}
}

func TestUnknownCitizenHasNoDetails(t *testing.T) {
	client, _ := fakeAuth(t, 404, `{"code":"not_found"}`)

	fields, err := client.Details(context.Background(), owner(t))
	if err != nil || len(fields) != 0 {
		t.Fatalf("fields %v err %v", fields, err)
	}
}

func TestBadRepliesAreRefused(t *testing.T) {
	for name, tc := range map[string]struct {
		status int
		body   string
	}{
		"down":          {503, `{"code":"unavailable"}`},
		"unknown field": {200, `{"fields":{"nic_number":"000000000V"}}`},
		"extra key":     {200, `{"fields":{},"owner":"x"}`},
		"no fields":     {200, `{}`},
		"control char":  {200, "{\"fields\":{\"district\":\"Test\\u0007ville\"}}"},
		"too long":      {200, `{"fields":{"district":"` + strings.Repeat("x", 301) + `"}}`},
		"not json":      {200, `<html>`},
	} {
		t.Run(name, func(t *testing.T) {
			client, _ := fakeAuth(t, tc.status, tc.body)
			if _, err := client.Details(context.Background(), owner(t)); err == nil {
				t.Fatal("bad reply accepted")
			}
		})
	}
}

func TestMergeKeepsDocumentValues(t *testing.T) {
	current := profile.Profile{Version: 1, Fields: map[string]profile.ProfileField{
		"address_line_1": {Value: "From the NIC", Source: profile.SourceDocument},
		"district":       {Value: "", Source: profile.SourceDocument},
	}}
	details := map[string]string{"address_line_1": "From the Profile page", "district": "Testville", "mobile_number": "0771234567"}

	merged := Merge(current, details)

	if merged.Fields["address_line_1"].Value != "From the NIC" || merged.Fields["address_line_1"].Source != profile.SourceDocument {
		t.Fatalf("document value replaced: %+v", merged.Fields["address_line_1"].Source)
	}

	if merged.Fields["district"].Value != "Testville" || merged.Fields["mobile_number"].Source != SourceProfile {
		t.Fatal("profile values not added")
	}

	if current.Fields["district"].Value != "" {
		t.Fatal("the original profile was changed")
	}
}

func TestLoadConfig(t *testing.T) {
	t.Setenv("CORE_AUTH_DETAILS_URL", "")
	if c, err := LoadConfig(); err != nil || c.Enabled {
		t.Fatalf("unset: %v", err)
	}

	t.Setenv("CORE_AUTH_DETAILS_URL", "https://localhost:5001/internal/v1/citizen-details")
	t.Setenv("CORE_AUTH_DETAILS_TOKEN", testToken)
	c, err := LoadConfig()
	if err != nil || !c.Enabled || strings.Contains(fmt.Sprint(c), testToken) {
		t.Fatalf("valid: %v", err)
	}

	for name, env := range map[string][2]string{
		"plain http":  {"http://localhost:5001/x", testToken},
		"short token": {"https://localhost:5001/x", "short"},
		"query":       {"https://localhost:5001/x?a=1", testToken},
	} {
		t.Setenv("CORE_AUTH_DETAILS_URL", env[0])
		t.Setenv("CORE_AUTH_DETAILS_TOKEN", env[1])
		if _, err := LoadConfig(); err == nil {
			t.Fatalf("%s accepted", name)
		}
	}
}
