// Package chat connects the core service to the knowledge agent.
package chat

import (
	"context"
	"errors"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/chatcontract"
)

var (
	ErrUnavailable = errors.New("knowledge agent unavailable")
	ErrResponse    = errors.New("invalid knowledge agent response")

	// ErrNotFound: the agent has no such conversation for this citizen (unknown or another citizen's).
	ErrNotFound = errors.New("conversation not found")

	// ErrBusy: the agent is still answering the same question in this conversation.
	ErrBusy = errors.New("question is still being answered")
)

// maxCitizenLength matches the agent's limit for a Keycloak subject.
const maxCitizenLength = 255

// maxTicketLength matches the limit the agent and mcp-tool-service enforce on a citizen ticket.
const maxTicketLength = 4096

type Agent interface {
	Ask(context.Context, chatcontract.Question) (chatcontract.Reply, error)
}

// StreamingAgent is additive: legacy and injected agents need only Ask.
type StreamingAgent interface {
	AskStream(context.Context, chatcontract.Question, func(string) error) (chatcontract.Reply, error)
}

type requestIDKey struct{}

// WithRequestID lets the HTTP adapter forward the core request ID upstream, so
// one question can be followed through core, agent and knowledge-service logs.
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

type citizenKey struct{}

// WithCitizen carries the verified token subject to the HTTP adapter, which sends it
// as X-GovAI-Citizen. agent-service owns conversations and checks ownership with it.
func WithCitizen(ctx context.Context, subject string) context.Context {
	return context.WithValue(ctx, citizenKey{}, subject)
}

func citizenFrom(ctx context.Context) string {
	subject, _ := ctx.Value(citizenKey{}).(string)
	if len(subject) == 0 || len(subject) > maxCitizenLength {
		return ""
	}

	// Printable ASCII only, so the value is a safe header
	for _, r := range subject {
		if r <= 32 || r >= 127 {
			return ""
		}
	}

	return subject
}

type ticketKey struct{}

// WithTicket carries the citizen ticket core minted for this chat; the HTTP adapter sends it as X-GovAI-Citizen-Ticket.
func WithTicket(ctx context.Context, ticket string) context.Context {
	return context.WithValue(ctx, ticketKey{}, ticket)
}

// RequestID returns the request ID set by WithRequestID, or "" when it is missing or unsafe.
func RequestID(ctx context.Context) string {
	return requestIDFrom(ctx)
}

func ticketFrom(ctx context.Context) string {
	ticket, _ := ctx.Value(ticketKey{}).(string)
	if len(ticket) == 0 || len(ticket) > maxTicketLength {
		return ""
	}

	// Printable ASCII only, so the value is a safe header
	for _, r := range ticket {
		if r <= 32 || r >= 127 {
			return ""
		}
	}

	return ticket
}
