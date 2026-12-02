// Package recipient resolves current verified recipients through auth-service.
package recipient

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/mail"
	"net/url"
	"os"
	"regexp"
	"strings"
	"time"

	contract "github.com/CheraX-AI/govai-agentic-platform/backend/pkg/notificationcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/notification-service/internal/features/inbox"
)

var (
	ErrConfiguration = errors.New("invalid notification recipient lookup configuration")
	ErrUnavailable   = errors.New("notification recipient lookup unavailable")
	ErrIneligible    = errors.New("notification recipient is not eligible")
)

type private struct{}

func (private) Format(
	w fmt.State,
	_ rune,
) {
	_, _ = io.WriteString(w, "[REDACTED recipient data]")
}

func (private) LogValue() slog.Value {
	return slog.StringValue("[REDACTED recipient data]")
}
func (private) MarshalJSON() ([]byte, error) { return []byte(`"[REDACTED recipient data]"`), nil }

type Address struct {
	private
	email string
}

func (a Address) Email() string { return a.email }

type Config struct {
	private
	Issuer, URL, Token, CAFile string
	Timeout                    time.Duration
	RootCAs                    *x509.CertPool
}
type Auth struct {
	config Config
	client *http.Client
}

var subjectID = regexp.MustCompile(`^[A-Za-z0-9_-]{1,128}$`)

var eventID = regexp.MustCompile(
	`^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`,
)

// New accepts an exact HTTPS endpoint and an independent service-to-service token.
// Neither Keycloak credentials nor browser session cookies are accepted here.

func New(cfg Config) (*Auth, error) {
	u, err := url.Parse(cfg.URL)
	if err != nil || contract.ValidateIssuer(cfg.Issuer) != nil ||
		u.Scheme != "https" || u.Hostname() == "" ||
		u.User != nil || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" ||
		u.Path != "/internal/notifications/recipient" ||
		strings.ContainsAny(cfg.URL, "\\ \t\r\n") ||
		len(cfg.Token) < 32 || len(cfg.Token) > 256 ||
		cfg.Timeout < time.Second ||
		cfg.Timeout > 15*time.Second {
		return nil, ErrConfiguration
	}
	for _, c := range cfg.Token {
		if c < 33 || c > 126 {
			return nil, ErrConfiguration
		}
	}
	roots := cfg.RootCAs
	if cfg.CAFile != "" {
		data, err := os.ReadFile(cfg.CAFile)
		if err != nil {
			return nil, ErrConfiguration
		}
		roots, err = x509.SystemCertPool()
		if err != nil {
			roots = x509.NewCertPool()
		}
		if !roots.AppendCertsFromPEM(data) {
			return nil, ErrConfiguration
		}
	}
	if roots != nil {
		roots = roots.Clone()
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.Proxy = nil
	transport.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots}
	return &Auth{cfg, &http.Client{
		Transport: transport,
		Timeout:   cfg.Timeout,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}}, nil
}
func (a *Auth) Close() { a.client.CloseIdleConnections() }

// Resolve binds the reply to both the trusted owner and original auth outbox event.

func (a *Auth) Resolve(ctx context.Context, owner inbox.Owner, id string) (Address, error) {
	if owner.Issuer != a.config.Issuer || !subjectID.MatchString(owner.Subject) ||
		!eventID.MatchString(id) {
		return Address{}, ErrIneligible
	}
	payload, _ := json.Marshal(
		map[string]string{"event_id": id, "issuer": owner.Issuer, "subject": owner.Subject},
	)
	ctx, cancel := context.WithTimeout(ctx, a.config.Timeout)
	defer cancel()
	request, _ := http.NewRequestWithContext(
		ctx,
		http.MethodPost,
		a.config.URL,
		bytes.NewReader(payload),
	)
	request.GetBody = nil
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Authorization", "Bearer "+a.config.Token)
	response, err := a.client.Do(request)
	if err != nil {
		return Address{}, ErrUnavailable
	}
	defer response.Body.Close()
	if response.StatusCode == http.StatusNotFound {
		return Address{}, ErrIneligible
	}
	if response.StatusCode != http.StatusOK {
		return Address{}, ErrUnavailable
	}
	data, err := io.ReadAll(io.LimitReader(response.Body, 4097))
	if err != nil || len(data) > 4096 {
		return Address{}, ErrUnavailable
	}
	var value struct {
		EventID string `json:"event_id"`
		Issuer  string `json:"issuer"`
		Subject string `json:"subject"`
		Email   string `json:"email"`
	}
	if json.Unmarshal(data, &value) != nil || value.EventID != id || value.Issuer != owner.Issuer ||
		value.Subject != owner.Subject ||
		!validAddress(value.Email) {
		return Address{}, ErrUnavailable
	}
	return Address{email: value.Email}, nil
}
func validAddress(email string) bool {
	if email == "" || len(email) > 254 {
		return false
	}
	for _, c := range email {
		if c < 33 || c > 126 {
			return false
		}
	}
	value, err := mail.ParseAddress(email)
	return err == nil && value.Address == email
}
