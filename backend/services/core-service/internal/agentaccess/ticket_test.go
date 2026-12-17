package agentaccess

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

const (
	testIssuer  = "https://issuer.example.test"
	testSubject = "subject-1"
	testToken   = "0123456789abcdef0123456789abcdef-token"
)

var testNow = time.Date(2026, 12, 17, 10, 0, 0, 0, time.UTC)

func testKey(fill byte) []byte {
	key := make([]byte, 32)
	for i := range key {
		key[i] = fill
	}

	return key
}

func testAccess(t *testing.T, key []byte, now time.Time) *Access {
	t.Helper()

	access, err := New(Config{Enabled: true, TicketKey: key, ServiceToken: testToken}, func() time.Time { return now })
	if err != nil {
		t.Fatal(err)
	}

	return access
}

// signed builds a correctly signed ticket from raw payload JSON.
func signed(key []byte, payload string) string {
	body := "v1." + base64.RawURLEncoding.EncodeToString([]byte(payload))
	mac := hmac.New(sha256.New, key)
	_, _ = mac.Write([]byte(body))

	return body + "." + base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
}

func TestMintedTicketVerifiesForEveryScope(t *testing.T) {
	access := testAccess(t, testKey(1), testNow)

	ticket, err := access.Mint(testIssuer, testSubject, "req-1", testNow.Add(30*time.Second))
	if err != nil {
		t.Fatal(err)
	}

	for _, scope := range citizen.TicketScopes() {
		owner, err := access.Verify(ticket, scope)
		if err != nil || owner.Issuer != testIssuer || owner.Subject != testSubject {
			t.Fatalf("scope %s: %v", scope, err)
		}
	}
}

func TestTicketNeverContainsTheKeyOrToken(t *testing.T) {
	access := testAccess(t, testKey(1), testNow)

	ticket, err := access.Mint(testIssuer, testSubject, "", testNow.Add(30*time.Second))
	if err != nil {
		t.Fatal(err)
	}

	if strings.Contains(ticket, testToken) || strings.Contains(ticket, string(testKey(1))) {
		t.Fatal("the ticket holds a secret")
	}
}

func TestTamperedOrForeignTicketsAreRefused(t *testing.T) {
	access := testAccess(t, testKey(1), testNow)

	ticket, err := access.Mint(testIssuer, testSubject, "", testNow.Add(30*time.Second))
	if err != nil {
		t.Fatal(err)
	}

	parts := strings.Split(ticket, ".")
	other := base64.RawURLEncoding.EncodeToString([]byte(`{"iss":"x","sub":"y","scopes":["profile:read"],"exp":9999999999}`))
	bad := []string{
		parts[0] + "." + other + "." + parts[2],
		parts[0] + "." + parts[1] + "." + base64.RawURLEncoding.EncodeToString([]byte("not the signature")),
		"v2." + parts[1] + "." + parts[2],
		parts[0] + "." + parts[1],
		ticket + ".extra",
		"",
		strings.Repeat("a", maxTicketLength+1),
	}

	for _, ticket := range bad {
		if _, err := access.Verify(ticket, citizen.ScopeProfileRead); !errors.Is(err, ErrTicket) {
			t.Fatalf("expected ErrTicket, got %v", err)
		}
	}

	foreign := testAccess(t, testKey(2), testNow)
	if _, err := foreign.Verify(ticket, citizen.ScopeProfileRead); !errors.Is(err, ErrTicket) {
		t.Fatal("a ticket signed by another key must be refused")
	}
}

func TestExpiryWindow(t *testing.T) {
	access := testAccess(t, testKey(1), testNow)

	ticket, err := access.Mint(testIssuer, testSubject, "", testNow.Add(30*time.Second))
	if err != nil {
		t.Fatal(err)
	}

	later := testAccess(t, testKey(1), testNow.Add(31*time.Second))
	if _, err := later.Verify(ticket, citizen.ScopeProfileRead); !errors.Is(err, ErrTicket) {
		t.Fatal("an expired ticket must be refused")
	}

	far := signed(testKey(1), `{"iss":"`+testIssuer+`","sub":"`+testSubject+`","scopes":["profile:read"],"exp":`+
		"1797500000"+`}`)
	if _, err := access.Verify(far, citizen.ScopeProfileRead); !errors.Is(err, ErrTicket) {
		t.Fatal("an expiry beyond two minutes must be refused")
	}
}

func TestUnknownClaimAndMissingScopeAreRefused(t *testing.T) {
	access := testAccess(t, testKey(1), testNow)
	exp := testNow.Add(30 * time.Second).Unix()
	expText := strings.TrimSpace(strings.Replace(time.Unix(exp, 0).UTC().Format("x"), "x", "", 1))
	_ = expText

	extra := signed(testKey(1), `{"iss":"`+testIssuer+`","sub":"`+testSubject+`","scopes":["profile:read"],"exp":`+itoa(exp)+`,"admin":true}`)
	if _, err := access.Verify(extra, citizen.ScopeProfileRead); !errors.Is(err, ErrTicket) {
		t.Fatal("an unknown claim must be refused")
	}

	narrow := signed(testKey(1), `{"iss":"`+testIssuer+`","sub":"`+testSubject+`","scopes":["profile:read"],"exp":`+itoa(exp)+`}`)
	if _, err := access.Verify(narrow, citizen.ScopeDraftsWrite); !errors.Is(err, ErrScope) {
		t.Fatalf("expected ErrScope, got %v", err)
	}
}

func TestMintRefusesBadInput(t *testing.T) {
	access := testAccess(t, testKey(1), testNow)

	cases := []struct {
		name                       string
		issuer, subject, requestID string
		expires                    time.Time
	}{
		{"invalid owner", "", testSubject, "", testNow.Add(time.Second)},
		{"past expiry", testIssuer, testSubject, "", testNow.Add(-time.Second)},
		{"too far", testIssuer, testSubject, "", testNow.Add(MaxLifetime + time.Second)},
		{"long request id", testIssuer, testSubject, strings.Repeat("a", 65), testNow.Add(time.Second)},
	}

	for _, test := range cases {
		if _, err := access.Mint(test.issuer, test.subject, test.requestID, test.expires); !errors.Is(err, ErrTicket) {
			t.Fatalf("%s: expected ErrTicket, got %v", test.name, err)
		}
	}
}

func TestNewRefusesWeakSecrets(t *testing.T) {
	now := func() time.Time { return testNow }

	if _, err := New(Config{TicketKey: make([]byte, 31), ServiceToken: testToken}, now); !errors.Is(err, ErrConfig) {
		t.Fatal("a short key must be refused")
	}

	if _, err := New(Config{TicketKey: testKey(1), ServiceToken: "short"}, now); !errors.Is(err, ErrConfig) {
		t.Fatal("a short token must be refused")
	}

	if _, err := New(Config{TicketKey: testKey(1), ServiceToken: testToken}, nil); !errors.Is(err, ErrConfig) {
		t.Fatal("a missing clock must be refused")
	}
}

func itoa(value int64) string {
	digits := ""
	for value > 0 {
		digits = string(rune('0'+value%10)) + digits
		value /= 10
	}

	return digits
}
