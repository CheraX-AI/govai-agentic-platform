package history

import (
	"context"
	"crypto/tls"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"mime"
	"net"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
)

// MaxTimeout keeps history calls well inside auth-service's 10s web budget.
const MaxTimeout = 8 * time.Second

// agentConversationsPath is agent-service's conversation route.
const agentConversationsPath = "/api/v1/conversations"

// HTTPConfig is server-owned: the same agent host, token and mode as chat.
type HTTPConfig struct {
	URL, AuthMode, BearerToken string
	Timeout                    time.Duration
}

// Format hides the value when it is printed with fmt (Println, Printf, Sprintf).
func (HTTPConfig) Format(output fmt.State, _ rune) {
	_, _ = io.WriteString(output, "[REDACTED]")
}

// LogValue hides the value when it is written to a slog log.
func (HTTPConfig) LogValue() slog.Value {
	return slog.StringValue("[REDACTED]")
}

// ConversationsURL turns the agent chat URL (…/api/v1/chat) into its conversations URL; ok is false for any other path.
func ConversationsURL(chatURL string) (string, bool) {
	u, err := url.Parse(chatURL)
	if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.RawQuery != "" ||
		u.Fragment != "" || !strings.HasSuffix(u.Path, "/api/v1/chat") {
		return "", false
	}

	u.Path = strings.TrimSuffix(u.Path, "/api/v1/chat") + agentConversationsPath
	return u.String(), true
}

type HTTPAgent struct {
	cfg       HTTPConfig
	client    *http.Client
	transport *http.Transport
}

var _ Agent = (*HTTPAgent)(nil)

// NewHTTP builds the bounded agent client; it never follows redirects or uses a proxy.
func NewHTTP(c HTTPConfig, client *http.Client) (*HTTPAgent, error) {
	u, err := url.Parse(c.URL)
	if err != nil || client == nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil ||
		!strings.HasSuffix(u.Path, agentConversationsPath) || c.Timeout < 10*time.Millisecond || c.Timeout > MaxTimeout {
		return nil, ErrUnavailable
	}

	switch c.AuthMode {
	case "none":
		if ip := net.ParseIP(u.Hostname()); ip == nil || !ip.IsLoopback() || c.BearerToken != "" {
			return nil, ErrUnavailable
		}
	case "bearer":
		if c.BearerToken == "" || len(c.BearerToken) > 8192 || strings.ContainsFunc(c.BearerToken, func(r rune) bool { return r <= 32 || r >= 127 }) {
			return nil, ErrUnavailable
		}
	default:
		return nil, ErrUnavailable
	}

	raw := client.Transport
	if raw == nil {
		raw = http.DefaultTransport
	}

	transport, ok := raw.(*http.Transport)
	if !ok || transport == nil {
		return nil, ErrUnavailable
	}

	transport = transport.Clone()
	if transport.TLSClientConfig == nil {
		transport.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12}
	} else if transport.TLSClientConfig.InsecureSkipVerify {
		return nil, ErrUnavailable
	} else if transport.TLSClientConfig.MinVersion < tls.VersionTLS12 {
		transport.TLSClientConfig.MinVersion = tls.VersionTLS12
	}

	transport.Proxy = nil
	transport.DisableCompression = true
	transport.MaxResponseHeaderBytes = 16 << 10
	transport.ResponseHeaderTimeout = c.Timeout
	transport.TLSHandshakeTimeout = 5 * time.Second
	transport.MaxConnsPerHost = 8
	bounded := *client
	bounded.Transport = transport
	bounded.Jar = nil
	bounded.Timeout = c.Timeout
	bounded.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	return &HTTPAgent{cfg: c, client: &bounded, transport: transport}, nil
}

func (a *HTTPAgent) Close() { a.transport.CloseIdleConnections() }

func (a *HTTPAgent) List(ctx context.Context, citizen string, offset, limit int) (chatcontract.ConversationPage, error) {
	query := url.Values{"offset": {strconv.Itoa(offset)}, "limit": {strconv.Itoa(limit)}}
	body, err := a.call(ctx, http.MethodGet, citizen, "", "?"+query.Encode())
	if err != nil {
		return chatcontract.ConversationPage{}, err
	}

	page, err := chatcontract.DecodeConversationPage(body)
	if err != nil {
		return chatcontract.ConversationPage{}, ErrResponse
	}

	return page, nil
}

func (a *HTTPAgent) Turns(ctx context.Context, citizen, conversationID string, before, limit int) (chatcontract.TurnPage, error) {
	query := url.Values{"limit": {strconv.Itoa(limit)}}
	if before > 0 {
		query.Set("before", strconv.Itoa(before))
	}

	body, err := a.call(ctx, http.MethodGet, citizen, conversationID, "/"+conversationID+"/turns?"+query.Encode())
	if err != nil {
		return chatcontract.TurnPage{}, err
	}

	page, err := chatcontract.DecodeTurnPage(body)
	if err != nil {
		return chatcontract.TurnPage{}, ErrResponse
	}

	return page, nil
}

func (a *HTTPAgent) Delete(ctx context.Context, citizen, conversationID string) error {
	_, err := a.call(ctx, http.MethodDelete, citizen, conversationID, "/"+conversationID)
	return err
}

// call sends one request; only the citizen, request ID and service token go upstream.
func (a *HTTPAgent) call(ctx context.Context, method, citizen, conversationID, suffix string) ([]byte, error) {
	if !validCitizen(citizen) || (conversationID != "" && !chatcontract.ValidConversationID(conversationID)) {
		return nil, ErrUnavailable
	}

	ctx, cancel := context.WithTimeout(ctx, a.cfg.Timeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, method, a.cfg.URL+suffix, nil)
	if err != nil {
		return nil, ErrUnavailable
	}

	req.Header.Set("Accept", "application/json")
	if a.cfg.AuthMode == "bearer" {
		req.Header.Set("Authorization", "Bearer "+a.cfg.BearerToken)
	}

	req.Header.Set("X-GovAI-Citizen", citizen)
	if id := requestIDFrom(ctx); id != "" {
		req.Header.Set("X-Request-ID", id)
	}

	response, err := a.client.Do(req)
	if err != nil {
		return nil, transportFailure(ctx, err)
	}

	defer response.Body.Close()
	switch {
	case method == http.MethodDelete && response.StatusCode == http.StatusNoContent:
		return nil, nil
	case method != http.MethodDelete && response.StatusCode == http.StatusOK:
	// A 404 means "not this citizen's conversation" only when one was named; otherwise the URL is wrong
	case response.StatusCode == http.StatusNotFound && conversationID != "":
		return nil, ErrNotFound
	case response.StatusCode == http.StatusConflict, response.StatusCode == http.StatusTooManyRequests, response.StatusCode >= 500:
		return nil, ErrUnavailable
	default:
		return nil, ErrResponse
	}

	media, params, err := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if err != nil || media != "application/json" || response.Header.Get("Content-Encoding") != "" ||
		response.ContentLength > chatcontract.MaxHistoryBytes {
		return nil, ErrResponse
	}

	for key, value := range params {
		if key != "charset" || !strings.EqualFold(value, "utf-8") {
			return nil, ErrResponse
		}
	}

	body, err := io.ReadAll(io.LimitReader(response.Body, chatcontract.MaxHistoryBytes+1))
	if err != nil {
		return nil, transportFailure(ctx, err)
	}

	if len(body) > chatcontract.MaxHistoryBytes {
		return nil, ErrResponse
	}

	return body, nil
}

// transportFailure keeps a timeout a timeout, so the handler can answer 504.
func transportFailure(ctx context.Context, err error) error {
	var netErr net.Error
	if errors.Is(ctx.Err(), context.DeadlineExceeded) || errors.Is(err, context.DeadlineExceeded) ||
		(errors.As(err, &netErr) && netErr.Timeout()) {
		return context.DeadlineExceeded
	}

	if ctx.Err() != nil {
		return ctx.Err()
	}

	return ErrUnavailable
}
