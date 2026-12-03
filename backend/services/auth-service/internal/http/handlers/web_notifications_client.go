package handler

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"io"
	"mime"
	"net/http"
	"strings"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/config"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/websession"
)

type NotificationClient struct {
	base      string
	http      *http.Client
	transport *http.Transport
}

// NewNotificationClient permits one HTTPS endpoint and never follows redirects.

func NewNotificationClient(endpoint string, roots *x509.CertPool) (*NotificationClient, error) {

	// Validate without reading process configuration or credentials.

	if !config.ValidNotificationEndpoint(endpoint) {
		return nil, websession.ErrUnavailable
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.Proxy = nil
	transport.DisableCompression = true
	transport.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots}
	transport.MaxResponseHeaderBytes = 16 << 10
	transport.MaxConnsPerHost = 8
	transport.TLSHandshakeTimeout = 5 * time.Second
	return &NotificationClient{endpoint, &http.Client{
		Transport: transport, Timeout: 7 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}, transport}, nil
}

func (c *NotificationClient) Close() { c.transport.CloseIdleConnections() }

// Forward sends only the session's access token and the operation's whitelisted fields.

func (c *NotificationClient) Forward(
	ctx context.Context, access string, q NotificationRequest,
) ([]byte, int, error) {
	if access == "" || len(access) > 16384 || strings.ContainsAny(access, " \t\r\n") {
		return nil, 0, websession.ErrDenied
	}
	method, path, body := notificationPath(q)
	request, err := http.NewRequestWithContext(ctx, method, c.base+path, bytes.NewReader(body))
	if err != nil {
		return nil, 0, websession.ErrUnavailable
	}
	request.Header.Set("Authorization", "Bearer "+access)
	request.Header.Set("Accept", "application/json")
	if body != nil {
		request.Header.Set("Content-Type", "application/json")
	}
	response, err := c.http.Do(request)
	if err != nil {
		return nil, 0, websession.ErrUnavailable
	}
	defer response.Body.Close()
	status := response.StatusCode
	if status == 401 || status == 403 {
		return nil, 0, websession.ErrDenied
	}
	if status == 204 && q.Action == "read" {
		return nil, status, nil
	}
	if status == 400 || status == 404 || status == 429 {
		return nil, status, nil
	}
	if status != 200 {
		return nil, 0, websession.ErrUnavailable
	}
	media, _, err := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if err != nil || media != "application/json" || response.Header.Get("Content-Encoding") != "" {
		return nil, 0, websession.ErrUnavailable
	}
	data, err := io.ReadAll(io.LimitReader(response.Body, (256<<10)+1))
	if err != nil || len(data) > 256<<10 || !json.Valid(data) {
		return nil, 0, websession.ErrUnavailable
	}
	safe, err := notificationReply(q.Action, data)
	return safe, status, err
}
