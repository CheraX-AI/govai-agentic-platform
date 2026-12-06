package history

import (
	"context"
	"errors"
	"strconv"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/authn"
	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
	"github.com/gin-gonic/gin"
)

// Handler serves the citizen's history routes; mount it behind the same auth chain as chat.
type Handler struct {
	agent Agent
	slots chan struct{}
}

// NewHandler bounds concurrent history calls to the agent (default 8).
func NewHandler(agent Agent) (*Handler, error) {
	if agent == nil {
		return nil, ErrUnavailable
	}

	return &Handler{agent: agent, slots: make(chan struct{}, 8)}, nil
}

func fail(c *gin.Context, status int, code, message string) {
	c.AbortWithStatusJSON(status, gin.H{"error": message, "code": code})
}

// List: GET /api/chat/conversations?offset=&limit=
func (h *Handler) List(c *gin.Context) {
	query, ok := readQuery(c, "offset", "limit")
	if !ok {
		return
	}

	offset, okOffset := number(query, "offset", 0, 0, chatcontract.MaxHistoryOffset)
	limit, okLimit := number(query, "limit", chatcontract.DefaultHistoryPage, 1, chatcontract.MaxHistoryPage)
	if !okOffset || !okLimit {
		fail(c, 400, "invalid_request", "offset must be 0-10000 and limit 1-50.")
		return
	}

	h.run(c, func(ctx context.Context, citizen string) ([]byte, error) {
		page, err := h.agent.List(ctx, citizen, offset, limit)
		if err != nil {
			return nil, err
		}

		return chatcontract.EncodeConversationPage(page)
	})
}

// Turns: GET /api/chat/conversations/:id/turns?before=&limit=
func (h *Handler) Turns(c *gin.Context) {
	id, ok := conversationID(c)
	if !ok {
		return
	}

	query, ok := readQuery(c, "before", "limit")
	if !ok {
		return
	}

	before, okBefore := number(query, "before", 0, 1, chatcontract.MaxTurnSeq)
	limit, okLimit := number(query, "limit", chatcontract.DefaultHistoryPage, 1, chatcontract.MaxHistoryPage)
	if !okBefore || !okLimit {
		fail(c, 400, "invalid_request", "before must be 1-1000000 and limit 1-50.")
		return
	}

	h.run(c, func(ctx context.Context, citizen string) ([]byte, error) {
		page, err := h.agent.Turns(ctx, citizen, id, before, limit)
		if err != nil {
			return nil, err
		}

		return chatcontract.EncodeTurnPage(page)
	})
}

// Delete: DELETE /api/chat/conversations/:id
func (h *Handler) Delete(c *gin.Context) {
	id, ok := conversationID(c)
	if !ok {
		return
	}

	if _, ok := readQuery(c); !ok {
		return
	}

	h.run(c, func(ctx context.Context, citizen string) ([]byte, error) {
		return nil, h.agent.Delete(ctx, citizen, id)
	})
}

// run calls the agent as the verified citizen and maps its errors to the shared envelope.
func (h *Handler) run(c *gin.Context, call func(context.Context, string) ([]byte, error)) {
	identity, ok := authn.Current(c)
	if !ok || !validCitizen(identity.Subject) {
		fail(c, 401, "unauthorized", "Authentication required.")
		return
	}

	select {
	case h.slots <- struct{}{}:
		defer func() { <-h.slots }()
	default:
		c.Header("Retry-After", "1")
		fail(c, 503, "history_busy", "Chat history is busy. Try again shortly.")
		return
	}

	// The owner is always the verified token subject, never a client value
	ctx := WithRequestID(c.Request.Context(), c.Writer.Header().Get("X-Request-ID"))
	body, err := call(ctx, identity.Subject)
	if err == nil && ctx.Err() != nil {
		err = ctx.Err()
	}

	switch {
	case err == nil && body == nil:
		c.Status(204)
	case err == nil:
		c.Data(200, "application/json; charset=utf-8", body)
	case errors.Is(err, context.DeadlineExceeded):
		fail(c, 504, "history_timeout", "Chat history request timed out.")
	case errors.Is(err, ErrNotFound):
		fail(c, 404, "conversation_not_found", "Conversation not found.")
	case errors.Is(err, ErrResponse), errors.Is(err, chatcontract.ErrResponse):
		fail(c, 502, "invalid_agent_response", "Unable to read chat history.")
	default:
		fail(c, 503, "history_unavailable", "Chat history temporarily unavailable. Try again later.")
	}
}

func conversationID(c *gin.Context) (string, bool) {
	id := c.Param("id")
	if !chatcontract.ValidConversationID(id) {
		fail(c, 400, "invalid_conversation_id", "conversation_id must be a lowercase UUID.")
		return "", false
	}

	return id, true
}

// readQuery accepts only the named parameters, each at most once.
func readQuery(c *gin.Context, allowed ...string) (map[string]string, bool) {
	values := c.Request.URL.Query()
	result := map[string]string{}
	for key, list := range values {
		known := false
		for _, name := range allowed {
			known = known || key == name
		}

		if !known || len(list) != 1 {
			fail(c, 400, "invalid_request", "Unsupported query parameters.")
			return nil, false
		}

		result[key] = list[0]
	}

	return result, true
}

// number reads a plain decimal in min..max, or the fallback when the parameter is absent.
func number(query map[string]string, name string, fallback, min, max int) (int, bool) {
	text, ok := query[name]
	if !ok {
		return fallback, true
	}

	if text == "" || len(text) > 7 || (len(text) > 1 && text[0] == '0') {
		return 0, false
	}

	for _, r := range text {
		if r < '0' || r > '9' {
			return 0, false
		}
	}

	value, err := strconv.Atoi(text)
	if err != nil || value < min || value > max {
		return 0, false
	}

	return value, true
}
