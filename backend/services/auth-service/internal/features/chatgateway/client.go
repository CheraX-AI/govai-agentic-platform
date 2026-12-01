// Package chatgateway transports requests to the fixed Go core API, not Python.
package chatgateway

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
	"mime"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
)

var ErrUnavailable = errors.New("chat_gateway_unavailable")

var ErrTimeout = errors.New("chat_gateway_timeout")

var ErrDenied = errors.New("chat_gateway_denied")

var ErrResponse = errors.New("chat_gateway_invalid_response")

// ErrConversationNotFound means core rejected the conversation ID as unknown or
// not the citizen's. Core owns that decision; the gateway only passes it on.
var ErrConversationNotFound = errors.New("chat_gateway_conversation_not_found")

// maxErrorBytes bounds how much of a core error body is read.
const maxErrorBytes = 1 << 10

type Client struct {
	endpoint  string
	http      *http.Client
	transport *http.Transport
}

// Payload is untrusted upstream JSON. The HTTP adapter must validate its schema
// before returning it to the browser.
type Payload struct{ body []byte }

// Format hides the value when it is printed with fmt (Println, Printf, Sprintf).
func (Payload) Format(output fmt.State, _ rune) {
	_, _ = io.WriteString(output, "[REDACTED]")
}

// LogValue hides the value when it is written to a slog log.
func (Payload) LogValue() slog.Value {
	return slog.StringValue("[REDACTED]")
}

// MarshalJSON hides the value when it is converted to JSON.
func (Payload) MarshalJSON() ([]byte, error) {
	return []byte(`"[REDACTED]"`), nil
}

func (p Payload) Bytes() []byte { return bytes.Clone(p.body) }

// New builds the authenticated browser-to-core chat client.
func New(endpoint string, roots *x509.CertPool, timeout time.Duration) (*Client, error) {
	u, err := url.Parse(endpoint)
	if err != nil ||
		u.Scheme != "https" ||
		u.Hostname() == "" ||
		u.User != nil ||
		u.Path != "/api/chat/message" ||
		u.RawPath != "" ||
		u.RawQuery != "" ||
		u.ForceQuery ||
		u.Fragment != "" ||
		strings.ContainsAny(endpoint, "\\ \r\n\t#") ||
		timeout < time.Second ||
		timeout > time.Minute {
		return nil, ErrUnavailable
	}

	tr := http.DefaultTransport.(*http.Transport).Clone()
	tr.Proxy = nil
	tr.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots}
	tr.DisableCompression = true
	tr.MaxResponseHeaderBytes = 16 << 10
	tr.MaxConnsPerHost = 8
	tr.ResponseHeaderTimeout = timeout
	tr.TLSHandshakeTimeout = 5 * time.Second
	return &Client{
		endpoint:  endpoint,
		transport: tr,
		http: &http.Client{
			Transport:     tr,
			Timeout:       timeout,
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
	}, nil
}

func (c *Client) Close() { c.transport.CloseIdleConnections() }

// Ask never forwards cookies, caller headers or refresh tokens. Request parsing
// and session authorization belong to the gateway's HTTP/session adapters.
func (c *Client) Ask(ctx context.Context, access string, body []byte) (Payload, error) {
	return c.ask(ctx, access, body, nil)
}
func (c *Client) AskStream(ctx context.Context, access string, body []byte, emit func(string) error) (Payload, error) {
	return c.ask(ctx, access, body, emit)
}
func (c *Client) ask(ctx context.Context, access string, body []byte, emit func(string) error) (Payload, error) {
	if access == "" ||
		len(access) > 16384 ||
		strings.ContainsAny(access, " \t\r\n") ||
		len(body) > chatcontract.MaxRequestBytes ||
		!json.Valid(body) {
		return Payload{}, ErrUnavailable
	}

	req, err := http.NewRequestWithContext(ctx, "POST", c.endpoint, bytes.NewReader(body))
	if err != nil {
		return Payload{}, ErrUnavailable
	}

	req.Header.Set("Authorization", "Bearer "+access)
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json")
	if emit != nil {
		req.Header.Set("Accept", chatcontract.StreamMedia)
	}
	response, err := c.http.Do(req)
	if err != nil {
		if errors.Is(err, context.DeadlineExceeded) || errors.Is(ctx.Err(), context.DeadlineExceeded) {
			return Payload{}, ErrTimeout
		}

		return Payload{}, ErrUnavailable
	}

	defer response.Body.Close()
	if response.StatusCode == 401 || response.StatusCode == 403 {
		return Payload{}, ErrDenied
	}

	if response.StatusCode == 504 {
		return Payload{}, ErrTimeout
	}

	if response.StatusCode == 404 && conversationNotFound(response.Body) {
		return Payload{}, ErrConversationNotFound
	}

	if response.StatusCode != 200 {
		return Payload{}, ErrUnavailable
	}

	media, _, err := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if err != nil || (media != "application/json" && !(emit != nil && media == chatcontract.StreamMedia)) || response.Header.Get("Content-Encoding") != "" {
		return Payload{}, ErrResponse
	}

	if media == chatcontract.StreamMedia {
		reply, err := chatcontract.ReadStream(response.Body, emit)
		if ctx.Err() != nil {
			if errors.Is(ctx.Err(), context.DeadlineExceeded) {
				return Payload{}, ErrTimeout
			}
			return Payload{}, ErrUnavailable
		}
		if err != nil {
			return Payload{}, ErrResponse
		}
		b, err := chatcontract.Encode(reply)
		if err != nil {
			return Payload{}, ErrResponse
		}
		return Payload{body: b}, nil
	}
	b, err := io.ReadAll(io.LimitReader(response.Body, chatcontract.MaxResponseBytes+1))
	if err != nil &&
		(errors.Is(err, context.DeadlineExceeded) ||
			errors.Is(ctx.Err(), context.DeadlineExceeded)) {
		return Payload{}, ErrTimeout
	}

	if err != nil || len(b) > chatcontract.MaxResponseBytes || !json.Valid(b) {
		return Payload{}, ErrResponse
	}

	return Payload{body: b}, nil
}

// conversationNotFound reports whether a core 404 is its conversation_not_found
// error, so other 404s (e.g. a wrong endpoint) stay generic failures.
func conversationNotFound(body io.Reader) bool {
	var failure struct {
		Code string `json:"code"`
	}

	data, err := io.ReadAll(io.LimitReader(body, maxErrorBytes+1))
	if err != nil || len(data) > maxErrorBytes || json.Unmarshal(data, &failure) != nil {
		return false
	}

	return failure.Code == "conversation_not_found"
}
