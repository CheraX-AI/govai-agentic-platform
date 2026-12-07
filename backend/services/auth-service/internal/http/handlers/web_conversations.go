package handler

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"regexp"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/chatgateway"
	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/websession"
	"github.com/gin-gonic/gin"
)

// maxHistoryRequestBytes bounds the small action body.
const maxHistoryRequestBytes = 1 << 10

// plainCount is a JSON integer without sign, fraction, exponent or leading zero.
var plainCount = regexp.MustCompile(`^(0|[1-9][0-9]{0,6})$`)

type ConversationForwarder interface {
	History(context.Context, string, chatgateway.HistoryRequest) (chatgateway.Payload, error)
}

type webConversations struct {
	upstream ConversationForwarder
	access   accessForwarder
}

// EnableConversations must run before serving; it shares the chat gateway's fixed core host.
func (h *WebSessionHandler) EnableConversations(upstream ConversationForwarder) error {
	access, ok := h.service.(accessForwarder)
	if !ok || upstream == nil {
		return chatgateway.ErrUnavailable
	}

	h.conversations = &webConversations{upstream, access}
	return nil
}

// Conversations lists, reads or deletes the session owner's saved chats; POST and CSRF even for reads.
func (h *WebSessionHandler) Conversations(c *gin.Context) {
	if h.conversations == nil {
		c.Status(404)
		return
	}

	ctx, done, ok := h.begin(c, true)
	if !ok {
		return
	}

	defer done()
	raw, ok := webCookie(c)
	if !ok {
		webFail(c, 401, "session_rejected")
		return
	}

	tokens := c.Request.Header.Values("X-CSRF-Token")
	if len(tokens) != 1 || !validWebSecret(tokens[0]) {
		webFail(c, 403, "csrf_required")
		return
	}

	media, params, err := mime.ParseMediaType(c.GetHeader("Content-Type"))
	if err != nil || media != "application/json" || len(params) > 1 ||
		(params["charset"] != "" && params["charset"] != "utf-8" && params["charset"] != "UTF-8") ||
		len(c.Request.Header.Values("Content-Type")) != 1 ||
		c.GetHeader("Content-Encoding") != "" || c.Request.URL.RawQuery != "" {
		errorResponse(c, 415, "unsupported_media_type", "Use UTF-8 JSON.")
		return
	}

	q, err := parseHistoryRequest(c.Request.Body)
	if err != nil {
		errorResponse(c, 400, "invalid_history_request", "The chat history request is invalid.")
		return
	}

	// The owner comes from the session's token in core, never from this body
	ctx = chatgateway.WithRequestID(ctx, c.Writer.Header().Get("X-Request-ID"))
	var encoded []byte
	err = h.conversations.access.WithAccess(ctx, raw, tokens[0], func(ctx context.Context, access string) error {
		payload, e := h.conversations.upstream.History(ctx, access, q)
		if e != nil || q.Action == chatgateway.ActionDelete {
			return e
		}

		encoded, e = historyReply(q.Action, payload.Bytes())
		return e
	})
	if err == nil && ctx.Err() != nil {
		err = chatgateway.ErrTimeout
	}

	switch {
	case err == nil && q.Action == chatgateway.ActionDelete:
		c.Status(204)
	case err == nil:
		c.Data(200, "application/json; charset=utf-8", encoded)
	case errors.Is(err, websession.ErrDenied), errors.Is(err, chatgateway.ErrDenied):
		webFail(c, 401, "session_rejected")
	case errors.Is(err, chatgateway.ErrConversationNotFound):
		errorResponse(c, 404, "conversation_not_found", "Conversation not found.")
	case errors.Is(err, chatgateway.ErrTimeout), errors.Is(err, context.DeadlineExceeded):
		errorResponse(c, 504, "history_timeout", "Chat history request timed out.")
	case errors.Is(err, chatgateway.ErrResponse), errors.Is(err, chatcontract.ErrResponse):
		errorResponse(c, 502, "invalid_history_response", "Unable to read chat history.")
	default:
		errorResponse(c, 503, "history_unavailable", "Chat history is temporarily unavailable.")
	}
}

// historyReply re-encodes only the checked page fields for the browser.
func historyReply(action string, body []byte) ([]byte, error) {
	if action == chatgateway.ActionList {
		page, err := chatcontract.DecodeConversationPage(body)
		if err != nil {
			return nil, err
		}

		return chatcontract.EncodeConversationPage(page)
	}

	page, err := chatcontract.DecodeTurnPage(body)
	if err != nil {
		return nil, err
	}

	return chatcontract.EncodeTurnPage(page)
}

// parseHistoryRequest reads one object with exact-case fields, each once, allowed for its action.
func parseHistoryRequest(reader io.Reader) (chatgateway.HistoryRequest, error) {
	invalid := chatgateway.HistoryRequest{}
	body, err := io.ReadAll(io.LimitReader(reader, maxHistoryRequestBytes+1))
	if err != nil || len(body) > maxHistoryRequestBytes || !json.Valid(body) {
		return invalid, websession.ErrUnavailable
	}

	fields, err := historyFields(body)
	if err != nil {
		return invalid, err
	}

	var q chatgateway.HistoryRequest
	if json.Unmarshal(fields["action"], &q.Action) != nil {
		return invalid, websession.ErrUnavailable
	}

	allowed := map[string]bool{"action": true}
	q.Limit = chatcontract.DefaultHistoryPage
	switch q.Action {
	case chatgateway.ActionList:
		allowed["offset"], allowed["limit"] = true, true
	case chatgateway.ActionTurns:
		allowed["conversation_id"], allowed["before"], allowed["limit"] = true, true, true
	case chatgateway.ActionDelete:
		allowed["conversation_id"] = true
	default:
		return invalid, websession.ErrUnavailable
	}

	for name := range fields {
		if !allowed[name] {
			return invalid, websession.ErrUnavailable
		}
	}

	ok := readCount(fields, "offset", &q.Offset, 0, chatcontract.MaxHistoryOffset) &&
		readCount(fields, "limit", &q.Limit, 1, chatcontract.MaxHistoryPage) &&
		readCount(fields, "before", &q.Before, 1, chatcontract.MaxTurnSeq)
	if !ok {
		return invalid, websession.ErrUnavailable
	}

	if allowed["conversation_id"] {
		raw, present := fields["conversation_id"]
		if !present || json.Unmarshal(raw, &q.ConversationID) != nil || !chatcontract.ValidConversationID(q.ConversationID) {
			return invalid, websession.ErrUnavailable
		}
	}

	return q, nil
}

// historyFields rejects duplicates, non-objects and trailing JSON.
func historyFields(body []byte) (map[string]json.RawMessage, error) {
	decoder := json.NewDecoder(bytes.NewReader(body))
	token, err := decoder.Token()
	if err != nil || token != json.Delim('{') {
		return nil, websession.ErrUnavailable
	}

	fields := map[string]json.RawMessage{}
	for decoder.More() {
		key, err := decoder.Token()
		name, ok := key.(string)
		if err != nil || !ok || fields[name] != nil {
			return nil, websession.ErrUnavailable
		}

		var value json.RawMessage
		if decoder.Decode(&value) != nil {
			return nil, websession.ErrUnavailable
		}

		fields[name] = value
	}

	if token, err = decoder.Token(); err != nil || token != json.Delim('}') || decoder.Decode(new(any)) != io.EOF {
		return nil, websession.ErrUnavailable
	}

	return fields, nil
}

// readCount sets target from an optional plain integer field in min..max.
func readCount(fields map[string]json.RawMessage, name string, target *int, min, max int) bool {
	raw, present := fields[name]
	if !present {
		return true
	}

	var value int
	if !plainCount.Match(raw) || json.Unmarshal(raw, &value) != nil || value < min || value > max {
		return false
	}

	*target = value
	return true
}
