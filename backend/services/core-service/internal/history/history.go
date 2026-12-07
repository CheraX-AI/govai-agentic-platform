// Package history lets a citizen list, read and delete their saved chats, which agent-service owns.
package history

import (
	"context"
	"errors"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
)

var (
	ErrUnavailable = errors.New("conversation history unavailable")
	ErrResponse    = errors.New("invalid conversation history response")

	// ErrNotFound: the conversation is unknown or another citizen's; both look the same.
	ErrNotFound = errors.New("conversation not found")
)

// Agent is the port to the service that owns conversations. citizen is always the verified token subject.
type Agent interface {
	List(ctx context.Context, citizen string, offset, limit int) (chatcontract.ConversationPage, error)
	Turns(ctx context.Context, citizen, conversationID string, before, limit int) (chatcontract.TurnPage, error)
	Delete(ctx context.Context, citizen, conversationID string) error
}

type requestIDKey struct{}

// WithRequestID lets the adapter forward core's request ID to the agent.
func WithRequestID(ctx context.Context, id string) context.Context {
	return context.WithValue(ctx, requestIDKey{}, id)
}

func requestIDFrom(ctx context.Context) string {
	id, _ := ctx.Value(requestIDKey{}).(string)
	if len(id) == 0 || len(id) > 64 {
		return ""
	}

	for _, r := range id {
		if !(r >= '0' && r <= '9' || r >= 'a' && r <= 'z' || r >= 'A' && r <= 'Z' || r == '-') {
			return ""
		}
	}

	return id
}

// validCitizen is 1-255 printable ASCII characters, the same rule the agent applies.
func validCitizen(subject string) bool {
	if len(subject) == 0 || len(subject) > 255 {
		return false
	}

	for _, r := range subject {
		if r <= 32 || r >= 127 {
			return false
		}
	}

	return true
}
