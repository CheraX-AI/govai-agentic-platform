package chatgateway

import (
	"context"
	"errors"
	"io"
	"mime"
	"net/http"
	"net/url"
	"strconv"
	"strings"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
)

// History actions the browser may ask for.
const (
	ActionList   = "list"
	ActionTurns  = "turns"
	ActionDelete = "delete"
)

// HistoryRequest is a checked browser history request; the owner is never part of it.
type HistoryRequest struct {
	Action         string
	ConversationID string
	Offset, Limit  int
	Before         int // 0 = newest page
}

// historyPath is core's conversation route, on the same host as the chat endpoint.
const historyPath = "/api/chat/conversations"

// History forwards one checked request to core with the session token; delete returns an empty payload.
func (c *Client) History(ctx context.Context, access string, q HistoryRequest) (Payload, error) {
	if access == "" || len(access) > 16384 || strings.ContainsAny(access, " \t\r\n") {
		return Payload{}, ErrUnavailable
	}

	method, target, ok := c.historyTarget(q)
	if !ok {
		return Payload{}, ErrUnavailable
	}

	req, err := http.NewRequestWithContext(ctx, method, target, nil)
	if err != nil {
		return Payload{}, ErrUnavailable
	}

	req.Header.Set("Authorization", "Bearer "+access)
	req.Header.Set("Accept", "application/json")
	if id, _ := ctx.Value(requestIDKey{}).(string); requestIDPattern.MatchString(id) {
		req.Header.Set("X-Request-ID", id)
	}

	response, err := c.http.Do(req)
	if err != nil {
		if errors.Is(err, context.DeadlineExceeded) || errors.Is(ctx.Err(), context.DeadlineExceeded) {
			return Payload{}, ErrTimeout
		}

		return Payload{}, ErrUnavailable
	}

	defer response.Body.Close()
	switch {
	case response.StatusCode == 401 || response.StatusCode == 403:
		return Payload{}, ErrDenied
	case response.StatusCode == 504:
		return Payload{}, ErrTimeout
	case response.StatusCode == 404 && q.Action != ActionList && errorCode(response.Body) == "conversation_not_found":
		return Payload{}, ErrConversationNotFound
	case q.Action == ActionDelete && response.StatusCode == 204:
		return Payload{}, nil
	case q.Action != ActionDelete && response.StatusCode == 200:
	case response.StatusCode == 502:
		return Payload{}, ErrResponse
	default:
		return Payload{}, ErrUnavailable
	}

	media, _, err := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if err != nil || media != "application/json" || response.Header.Get("Content-Encoding") != "" {
		return Payload{}, ErrResponse
	}

	body, err := io.ReadAll(io.LimitReader(response.Body, chatcontract.MaxHistoryBytes+1))
	if err != nil {
		if errors.Is(err, context.DeadlineExceeded) || errors.Is(ctx.Err(), context.DeadlineExceeded) {
			return Payload{}, ErrTimeout
		}

		return Payload{}, ErrUnavailable
	}

	if len(body) > chatcontract.MaxHistoryBytes {
		return Payload{}, ErrResponse
	}

	return Payload{body: body}, nil
}

// historyTarget builds core's URL from fixed paths and checked values only.
func (c *Client) historyTarget(q HistoryRequest) (string, string, bool) {
	base, err := url.Parse(c.endpoint)
	if err != nil {
		return "", "", false
	}

	base.Path = historyPath
	switch q.Action {
	case ActionList:
		if q.Offset < 0 || q.Offset > chatcontract.MaxHistoryOffset || q.Limit < 1 || q.Limit > chatcontract.MaxHistoryPage {
			return "", "", false
		}

		base.RawQuery = url.Values{"offset": {strconv.Itoa(q.Offset)}, "limit": {strconv.Itoa(q.Limit)}}.Encode()
		return http.MethodGet, base.String(), true
	case ActionTurns:
		if !chatcontract.ValidConversationID(q.ConversationID) || q.Before < 0 || q.Before > chatcontract.MaxTurnSeq ||
			q.Limit < 1 || q.Limit > chatcontract.MaxHistoryPage {
			return "", "", false
		}

		query := url.Values{"limit": {strconv.Itoa(q.Limit)}}
		if q.Before > 0 {
			query.Set("before", strconv.Itoa(q.Before))
		}

		base.Path += "/" + q.ConversationID + "/turns"
		base.RawQuery = query.Encode()
		return http.MethodGet, base.String(), true
	case ActionDelete:
		if !chatcontract.ValidConversationID(q.ConversationID) {
			return "", "", false
		}

		base.Path += "/" + q.ConversationID
		return http.MethodDelete, base.String(), true
	}

	return "", "", false
}
