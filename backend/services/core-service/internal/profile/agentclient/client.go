// Package agentclient calls agent-service's extraction endpoint over HTTPS.
package agentclient

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/profile"
)

const (
	maxResponseBytes = 256 << 10
	minTimeout       = 10 * time.Second
	maxTimeout       = 60 * time.Second
)

var errConfig = errors.New("invalid extraction agent configuration")

// Config is the extraction endpoint and its authentication.
type Config struct {
	URL, AuthMode, BearerToken string
	Timeout                    time.Duration
}

// Client implements profile.Extractor.
type Client struct {
	cfg  Config
	http *http.Client
}

var _ profile.Extractor = (*Client)(nil)

// New checks the settings and copies the HTTP client with the call timeout.
func New(cfg Config, client *http.Client) (*Client, error) {
	u, err := url.Parse(cfg.URL)
	if err != nil || client == nil || u.Scheme != "https" || u.Host == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return nil, errConfig
	}

	switch cfg.AuthMode {
	case "bearer":
		if cfg.BearerToken == "" {
			return nil, errConfig
		}
	case "none":
	default:
		return nil, errConfig
	}

	if cfg.Timeout < minTimeout || cfg.Timeout > maxTimeout {
		return nil, errConfig
	}

	copied := *client
	copied.Timeout = cfg.Timeout
	// A redirect would resend the citizen's images to another address
	copied.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }

	return &Client{cfg: cfg, http: &copied}, nil
}

type imageBody struct {
	Side      string `json:"side"`
	MediaType string `json:"media_type"`
	Data      string `json:"data"`
}

type requestBody struct {
	DocumentType string      `json:"document_type"`
	Images       []imageBody `json:"images"`
}

// Extract sends the images and returns the agent's JSON result; no citizen identity is sent.
func (c *Client) Extract(ctx context.Context, requestID, documentType string, images []profile.Image) ([]byte, error) {
	body := requestBody{DocumentType: documentType}
	for _, image := range images {
		body.Images = append(body.Images, imageBody{
			Side: image.Side, MediaType: "image/jpeg", Data: base64.StdEncoding.EncodeToString(image.JPEG),
		})
	}

	payload, err := json.Marshal(body)
	if err != nil {
		return nil, &profile.ExtractorError{Code: "agent_error"}
	}

	request, err := http.NewRequestWithContext(ctx, http.MethodPost, c.cfg.URL, bytes.NewReader(payload))
	if err != nil {
		return nil, &profile.ExtractorError{Code: "agent_error"}
	}

	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Accept", "application/json")
	request.Header.Set("X-Request-ID", requestID)
	if c.cfg.AuthMode == "bearer" {
		request.Header.Set("Authorization", "Bearer "+c.cfg.BearerToken)
	}

	response, err := c.http.Do(request)
	if err != nil {
		return nil, &profile.ExtractorError{Code: "agent_unavailable", Retryable: true}
	}
	defer response.Body.Close()

	data, err := io.ReadAll(io.LimitReader(response.Body, maxResponseBytes+1))
	if err != nil {
		return nil, &profile.ExtractorError{Code: "agent_unavailable", Retryable: true}
	}

	// The status decides first, so a large error page from a proxy keeps its status code
	if response.StatusCode != 200 {
		return nil, statusError(response.StatusCode, data)
	}
	if len(data) > maxResponseBytes {
		return nil, &profile.ExtractorError{Code: "invalid_agent_result"}
	}

	return data, nil
}

// statusError maps an HTTP status to a fixed failure code (plan section 5.1); nil for 200.
func statusError(status int, body []byte) error {
	switch status {
	case 200:
		return nil
	case 400:
		var detail struct {
			Code string `json:"code"`
		}
		if json.Unmarshal(body, &detail) == nil && detail.Code == "document_type_disabled" {
			return &profile.ExtractorError{Code: "document_type_disabled"}
		}

		return &profile.ExtractorError{Code: "invalid_request"}
	case 401, 403:
		return &profile.ExtractorError{Code: "agent_auth"}
	case 404:
		return &profile.ExtractorError{Code: "extraction_disabled"}
	case 413:
		return &profile.ExtractorError{Code: "image_too_large"}
	case 422:
		return &profile.ExtractorError{Code: "ocr_rejected"}
	case 429, 502, 503, 504:
		return &profile.ExtractorError{Code: "agent_unavailable", Retryable: true}
	}

	return &profile.ExtractorError{Code: "agent_error"}
}
