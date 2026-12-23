package agentaccess

import (
	"bytes"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"slices"
	"strings"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

const (
	ticketVersion   = "v1"
	maxTicketLength = 4096
	maxRequestID    = 64

	// MaxLifetime caps a ticket; core mints one per chat, which lasts at most a minute.
	MaxLifetime = 2 * time.Minute

	// TicketHeader carries the ticket from core to the agent, the agent to MCP, and MCP back to core.
	TicketHeader = "X-GovAI-Citizen-Ticket"
)

var (
	// ErrTicket is returned for any ticket that cannot be trusted.
	ErrTicket = errors.New("invalid citizen ticket")

	// ErrScope is returned for a valid ticket that does not grant the scope.
	ErrScope = errors.New("citizen ticket lacks the scope")
)

type claims struct {
	Issuer    string   `json:"iss"`
	Subject   string   `json:"sub"`
	Scopes    []string `json:"scopes"`
	Expires   int64    `json:"exp"`
	RequestID string   `json:"rid,omitempty"`
}

// Access mints and verifies tickets and checks the MCP service token; it never prints its keys.
type Access struct {
	key   []byte
	token []byte
	now   func() time.Time
}

// New builds Access from a loaded config; the key and token must be long enough.
func New(cfg Config, now func() time.Time) (*Access, error) {
	if len(cfg.TicketKey) < minKeyBytes || len(cfg.ServiceToken) < minTokenBytes || now == nil {
		return nil, ErrConfig
	}

	return &Access{
		key:   append([]byte(nil), cfg.TicketKey...),
		token: []byte("Bearer " + cfg.ServiceToken),
		now:   now,
	}, nil
}

// Mint signs a ticket for one citizen that expires at the given time, at most MaxLifetime from now.
func (a *Access) Mint(issuer, subject, requestID string, expires time.Time) (string, error) {
	if _, err := citizen.NewOwner(issuer, subject); err != nil || len(requestID) > maxRequestID {
		return "", ErrTicket
	}

	now := a.now()
	if !expires.After(now) || expires.After(now.Add(MaxLifetime)) {
		return "", ErrTicket
	}

	payload, err := json.Marshal(claims{
		Issuer:    issuer,
		Subject:   subject,
		Scopes:    citizen.TicketScopes(),
		Expires:   expires.Unix(),
		RequestID: requestID,
	})
	if err != nil {
		return "", ErrTicket
	}

	body := ticketVersion + "." + base64.RawURLEncoding.EncodeToString(payload)
	ticket := body + "." + base64.RawURLEncoding.EncodeToString(a.sign(body))
	if len(ticket) > maxTicketLength {
		return "", ErrTicket
	}

	return ticket, nil
}

// Verify checks the signature, the expiry and the scope, and returns the citizen the ticket names.
func (a *Access) Verify(ticket, scope string) (citizen.Owner, error) {
	if len(ticket) < 1 || len(ticket) > maxTicketLength {
		return citizen.Owner{}, ErrTicket
	}

	parts := strings.Split(ticket, ".")
	if len(parts) != 3 || parts[0] != ticketVersion {
		return citizen.Owner{}, ErrTicket
	}

	// The signature is checked before the payload is decoded
	signature, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil || !hmac.Equal(signature, a.sign(parts[0]+"."+parts[1])) {
		return citizen.Owner{}, ErrTicket
	}

	payload, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return citizen.Owner{}, ErrTicket
	}

	decoder := json.NewDecoder(bytes.NewReader(payload))
	decoder.DisallowUnknownFields()

	var c claims
	if decoder.Decode(&c) != nil || decoder.More() {
		return citizen.Owner{}, ErrTicket
	}

	owner, err := citizen.NewOwner(c.Issuer, c.Subject)
	if err != nil {
		return citizen.Owner{}, ErrTicket
	}

	now := a.now().Unix()
	if c.Expires <= now || c.Expires > now+int64(MaxLifetime/time.Second) {
		return citizen.Owner{}, ErrTicket
	}

	if !slices.Contains(c.Scopes, scope) {
		return citizen.Owner{}, ErrScope
	}

	return owner, nil
}

func (a *Access) sign(body string) []byte {
	mac := hmac.New(sha256.New, a.key)
	_, _ = mac.Write([]byte(body))

	return mac.Sum(nil)
}

// Format hides the keys when Access is printed with fmt.
func (*Access) Format(output fmt.State, _ rune) {
	_, _ = io.WriteString(output, "[REDACTED]")
}

// LogValue hides the keys when Access is written to a slog log.
func (*Access) LogValue() slog.Value {
	return slog.StringValue("[REDACTED]")
}
