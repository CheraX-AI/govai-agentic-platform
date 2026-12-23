package authdetails

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

const (
	requestTimeout = 3 * time.Second
	maxReplyBytes  = 16 << 10
	maxValueRunes  = 300
)

// fieldNames are the only form fields auth-service may fill; anything else in a reply is refused.
var fieldNames = map[string]bool{"address_line_1": true, "address_line_2": true, "district": true, "mobile_number": true}

// ErrUnavailable means auth-service could not answer; the error never holds a value.
var ErrUnavailable = errors.New("auth details unavailable")

// Client calls auth-service's internal citizen details route with the service token.
type Client struct {
	url, token string
	http       *http.Client
}

// New builds the client; a CA file, when set, is trusted besides the system roots.
func New(c Config) (*Client, error) {
	if !c.Enabled {
		return nil, ErrConfig
	}

	roots, err := x509.SystemCertPool()
	if err != nil {
		roots = x509.NewCertPool()
	}

	if c.CAFile != "" {
		pem, err := os.ReadFile(c.CAFile)
		if err != nil || !roots.AppendCertsFromPEM(pem) {
			return nil, ErrConfig
		}
	}

	transport := &http.Transport{TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots}}
	client := &http.Client{
		Transport:     transport,
		Timeout:       requestTimeout,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}

	return &Client{url: c.URL, token: c.Token, http: client}, nil
}

// Details returns the citizen's saved profile values by form field name; a citizen auth does not know gets none.
func (c *Client) Details(ctx context.Context, owner citizen.Owner) (map[string]string, error) {
	body, err := json.Marshal(map[string]string{"issuer": owner.Issuer, "subject": owner.Subject})
	if err != nil {
		return nil, ErrUnavailable
	}

	request, err := http.NewRequestWithContext(ctx, http.MethodPost, c.url, bytes.NewReader(body))
	if err != nil {
		return nil, ErrUnavailable
	}

	request.Header.Set("Authorization", "Bearer "+c.token)
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Accept", "application/json")

	response, err := c.http.Do(request)
	if err != nil {
		return nil, ErrUnavailable
	}
	defer response.Body.Close()

	if response.StatusCode == http.StatusNotFound {
		return map[string]string{}, nil
	}

	if response.StatusCode != http.StatusOK {
		return nil, ErrUnavailable
	}

	fields, ok := readFields(io.LimitReader(response.Body, maxReplyBytes+1))
	if !ok {
		return nil, ErrUnavailable
	}

	return fields, nil
}

// readFields accepts only {"fields": {name: value}} with known names and plain text values.
func readFields(reader io.Reader) (map[string]string, bool) {
	var reply struct {
		Fields map[string]string `json:"fields"`
	}

	raw, err := io.ReadAll(reader)
	if err != nil || len(raw) > maxReplyBytes {
		return nil, false
	}

	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&reply) != nil || reply.Fields == nil {
		return nil, false
	}

	for name, value := range reply.Fields {
		if !fieldNames[name] || !plainText(value) {
			return nil, false
		}
	}

	return reply.Fields, true
}

func plainText(value string) bool {
	runes := utf8.RuneCountInString(value)
	if runes < 1 || runes > maxValueRunes || !utf8.ValidString(value) {
		return false
	}

	for _, r := range value {
		if unicode.IsControl(r) {
			return false
		}
	}

	return true
}
