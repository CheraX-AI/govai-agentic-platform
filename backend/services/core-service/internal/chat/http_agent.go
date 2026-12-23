package chat

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"mime"
	"net"
	"net/http"
	"net/url"
	"path"
	"strconv"
	"strings"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
)

// budgetMargin is kept back from the time core waits, for the network and core's own reply.
const budgetMargin = 1500 * time.Millisecond

// HTTPConfig is server-owned. URL is the exact POST endpoint, not client input.
// Authentication is provisional pending the Python owner's contract agreement.
type HTTPConfig struct {
	URL, AuthMode, BearerToken string
	Timeout                    time.Duration
	MaxConns                   int // open connections to the agent (default 8, 1-64)
}

// Format hides the value when it is printed with fmt (Println, Printf, Sprintf).
func (HTTPConfig) Format(output fmt.State, _ rune) {
	_, _ = io.WriteString(output, "[REDACTED]")
}

// MarshalJSON hides the value when it is converted to JSON.
func (HTTPConfig) MarshalJSON() ([]byte, error) {
	return []byte(`"[REDACTED]"`), nil
}

// LogValue hides the value when it is written to a slog log.
func (HTTPConfig) LogValue() slog.Value {
	return slog.StringValue("[REDACTED]")
}

type HTTPAgent struct {
	client    *http.Client
	cfg       HTTPConfig
	transport *http.Transport
}

var _ Agent = (*HTTPAgent)(nil)

func ValidateHTTPConfig(c HTTPConfig) error {
	u, err := url.Parse(c.URL)
	if err != nil ||
		u.Hostname() == "" ||
		u.User != nil ||
		u.Opaque != "" ||
		u.RawQuery != "" ||
		u.ForceQuery ||
		u.Fragment != "" ||
		u.RawPath != "" ||
		len(c.URL) > 2048 ||
		strings.ContainsAny(c.URL, "\\\r\n\t %") {
		return ErrUnavailable
	}

	if u.Path != "" &&
		u.Path != "/" &&
		path.Clean(strings.TrimSuffix(u.Path, "/")) != strings.TrimSuffix(u.Path, "/") {
		return ErrUnavailable
	}

	ip := net.ParseIP(u.Hostname())
	loopback := ip != nil && ip.IsLoopback()
	if u.Scheme != "https" {
		return ErrUnavailable
	}

	switch c.AuthMode {
	case "none":
		if !loopback || c.BearerToken != "" {
			return ErrUnavailable
		}
	case "bearer":
		if u.Scheme != "https" || c.BearerToken == "" || len(c.BearerToken) > 8192 {
			return ErrUnavailable
		}
		for _, r := range c.BearerToken {
			if r <= 32 || r >= 127 {
				return ErrUnavailable
			}
		}
	default:
		return ErrUnavailable
	}

	if c.Timeout < 10*time.Millisecond || c.Timeout > time.Minute || c.MaxConns < 0 || c.MaxConns > 64 {
		return ErrUnavailable
	}

	return nil
}

func NewHTTP(c HTTPConfig, client *http.Client) (*HTTPAgent, error) {
	if ValidateHTTPConfig(c) != nil || client == nil {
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
	if transport.DialTLS != nil || transport.DialTLSContext != nil {
		return nil, ErrUnavailable
	}

	if c := transport.TLSClientConfig; c != nil &&
		(c.InsecureSkipVerify ||
			c.ServerName != "" ||
			c.VerifyConnection != nil ||
			c.VerifyPeerCertificate != nil) {
		return nil, ErrUnavailable
	}

	if transport.TLSClientConfig == nil {
		transport.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12}
	} else if transport.TLSClientConfig.MinVersion < tls.VersionTLS12 {
		transport.TLSClientConfig.MinVersion = tls.VersionTLS12
	}

	transport.Proxy = nil
	transport.DisableCompression = true
	transport.MaxResponseHeaderBytes = 16 << 10
	transport.ResponseHeaderTimeout = c.Timeout
	transport.TLSHandshakeTimeout = 5 * time.Second
	conns := c.MaxConns
	if conns == 0 {
		conns = 8
	}

	transport.MaxConnsPerHost = conns
	transport.MaxIdleConnsPerHost = conns
	transport.MaxIdleConns = conns
	bounded := *client
	bounded.Transport = transport
	bounded.Jar = nil
	bounded.Timeout = c.Timeout
	bounded.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	return &HTTPAgent{cfg: c, client: &bounded, transport: transport}, nil
}

// Format hides the value when it is printed with fmt (Println, Printf, Sprintf).
func (*HTTPAgent) Format(output fmt.State, _ rune) {
	_, _ = io.WriteString(output, "[REDACTED]")
}

// MarshalJSON hides the value when it is converted to JSON.
func (*HTTPAgent) MarshalJSON() ([]byte, error) {
	return []byte(`"[REDACTED]"`), nil
}

// LogValue hides the value when it is written to a slog log.
func (*HTTPAgent) LogValue() slog.Value {
	return slog.StringValue("[REDACTED]")
}

func (a *HTTPAgent) Close() { a.transport.CloseIdleConnections() }

func (a *HTTPAgent) Ask(ctx context.Context, q chatcontract.Question) (chatcontract.Reply, error) {
	return a.ask(ctx, q, nil)
}
func (a *HTTPAgent) AskStream(ctx context.Context, q chatcontract.Question, emit func(string) error) (chatcontract.Reply, error) {
	return a.ask(ctx, q, emit)
}
func (a *HTTPAgent) ask(ctx context.Context, q chatcontract.Question, emit func(string) error) (chatcontract.Reply, error) {
	// agent-service owns conversations: it needs the verified citizen to create one or check its owner.
	citizen := citizenFrom(ctx)
	if citizen == "" {
		return chatcontract.Reply{}, ErrUnavailable
	}

	// The injected port can be called independently of HTTP validation. Only the
	// question and the conversation and message IDs the citizen sent are in the body.
	request := map[string]string{"message": q.Text()}
	conversationID := q.ConversationID()
	if conversationID != "" {
		request["conversation_id"] = conversationID
	}

	messageID := q.MessageID()
	if messageID != "" {
		request["message_id"] = messageID
	}

	encoded, err := json.Marshal(request)
	if err != nil {
		return chatcontract.Reply{}, chatcontract.ErrInvalid
	}

	canonical, err := chatcontract.Parse(bytes.NewReader(encoded))
	if err != nil || canonical.Text() != q.Text() || canonical.ConversationID() != conversationID || canonical.MessageID() != messageID {
		return chatcontract.Reply{}, chatcontract.ErrInvalid
	}

	ctx, cancel := context.WithTimeout(ctx, a.cfg.Timeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, a.cfg.URL, bytes.NewReader(encoded))
	if err != nil {
		return chatcontract.Reply{}, ErrUnavailable
	}

	req.GetBody = nil
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", "application/json")
	if emit != nil {
		req.Header.Set("Accept", chatcontract.StreamMedia)
	}
	if a.cfg.AuthMode == "bearer" {
		req.Header.Set("Authorization", "Bearer "+a.cfg.BearerToken)
	}

	// Trusted by the agent only together with the service token
	req.Header.Set("X-GovAI-Citizen", citizen)

	// Sent only when core minted one; the agent passes it to MCP unread and only core verifies it
	if ticket := ticketFrom(ctx); ticket != "" {
		req.Header.Set("X-GovAI-Citizen-Ticket", ticket)
	}

	if id := requestIDFrom(ctx); id != "" {
		req.Header.Set("X-Request-ID", id)
	}

	// The time core will still wait, minus a margin, so the agent replies before core gives up
	if deadline, ok := ctx.Deadline(); ok {
		if budget := time.Until(deadline) - budgetMargin; budget > 0 {
			req.Header.Set("X-GovAI-Budget-Ms", strconv.FormatInt(budget.Milliseconds(), 10))
		}
	}

	response, err := a.client.Do(req)
	if err != nil {
		return chatcontract.Reply{}, transportFailure(ctx, err)
	}

	defer response.Body.Close()
	if ctx.Err() != nil {
		return chatcontract.Reply{}, ctx.Err()
	}

	switch {
	case response.StatusCode == http.StatusOK:
	// A 404 means "not this citizen's conversation" only when one was named; otherwise the URL is wrong
	case response.StatusCode == http.StatusNotFound && conversationID != "":
		return chatcontract.Reply{}, ErrNotFound
	case response.StatusCode == http.StatusConflict:
		return chatcontract.Reply{}, ErrBusy
	case response.StatusCode == 429 || response.StatusCode >= 500:
		return chatcontract.Reply{}, ErrUnavailable
	default:
		return chatcontract.Reply{}, ErrResponse
	}

	media, params, err := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if err != nil ||
		(media != "application/json" && !(emit != nil && media == chatcontract.StreamMedia)) ||
		len(response.Header.Values("Content-Type")) != 1 ||
		response.Header.Get("Content-Encoding") != "" ||
		response.ContentLength > chatcontract.MaxStreamBytes {
		return chatcontract.Reply{}, ErrResponse
	}

	for key, value := range params {
		if key != "charset" || !strings.EqualFold(value, "utf-8") {
			return chatcontract.Reply{}, ErrResponse
		}
	}

	if media == chatcontract.StreamMedia {
		reply, err := chatcontract.ReadStream(response.Body, emit)
		if ctx.Err() != nil {
			return chatcontract.Reply{}, ctx.Err()
		}
		return reply, err
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, chatcontract.MaxResponseBytes+1))
	if err != nil {
		return chatcontract.Reply{}, transportFailure(ctx, err)
	}

	if len(body) > chatcontract.MaxResponseBytes {
		return chatcontract.Reply{}, ErrResponse
	}

	reply, err := chatcontract.DecodeReply(body)
	if err != nil {
		return chatcontract.Reply{}, ErrResponse
	}

	return reply, nil
}

// transportFailure keeps a timeout a timeout: the client's own timers share the request's duration and may fire first
func transportFailure(ctx context.Context, err error) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}

	var netErr net.Error
	if errors.Is(err, context.DeadlineExceeded) || (errors.As(err, &netErr) && netErr.Timeout()) {
		return context.DeadlineExceeded
	}

	return ErrUnavailable
}
