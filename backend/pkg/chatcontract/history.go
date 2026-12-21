package chatcontract

import (
	"bytes"
	"encoding/json"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"
)

// History limits shared by core-service, auth-service and the web client.
const (
	MaxHistoryPage       = 50
	DefaultHistoryPage   = 20
	MaxHistoryOffset     = 10000
	MaxHistoryNextOffset = MaxHistoryOffset + MaxHistoryPage
	MaxTurnSeq           = 1000000
	MaxHistoryBytes      = 512 << 10
	MaxTitleRunes        = 200
	maxAnswerBytes       = 32 << 10
	maxTimeLength        = 40
)

// Conversation is one saved chat in a citizen's list. Title "" means untitled.
type Conversation struct {
	ID         string    `json:"id"`
	Title      string    `json:"title,omitempty"`
	CreatedAt  time.Time `json:"created_at"`
	LastTurnAt time.Time `json:"last_turn_at"`
}

// ConversationPage is newest first; NextOffset (0 = none) reads the next page.
type ConversationPage struct {
	Conversations []Conversation `json:"conversations"`
	NextOffset    int            `json:"next_offset,omitempty"`
}

// Turn is one answered question; blocks are built again from the answer and what was saved with it, and optional.
type Turn struct {
	Seq           int        `json:"seq"`
	Question      string     `json:"question"`
	Answer        string     `json:"answer"`
	CreatedAt     time.Time  `json:"created_at"`
	AnsweredAt    *time.Time `json:"answered_at,omitempty"`
	BlocksVersion int        `json:"blocks_version,omitempty"`
	Blocks        []Block    `json:"blocks,omitempty"`
}

// TurnPage is oldest first; NextBefore (0 = none) reads the older page.
type TurnPage struct {
	Turns      []Turn `json:"turns"`
	NextBefore int    `json:"next_before,omitempty"`
}

// DecodeConversationPage strictly reads an upstream conversation list.
func DecodeConversationPage(body []byte) (ConversationPage, error) {
	object, err := historyObject(body, "conversations", "next_offset")
	if err != nil {
		return ConversationPage{}, err
	}

	var items []json.RawMessage
	if err := rawArray(object["conversations"], &items); err != nil || len(items) > MaxHistoryPage {
		return ConversationPage{}, ErrResponse
	}

	page := ConversationPage{Conversations: []Conversation{}}
	if page.NextOffset, err = optionalCount(object, "next_offset", MaxHistoryNextOffset); err != nil {
		return ConversationPage{}, err
	}

	for _, item := range items {
		values, err := fields(item, "id", "title", "created_at", "last_turn_at")
		if err != nil {
			return ConversationPage{}, ErrResponse
		}

		var conversation Conversation
		if conversation.ID, err = strictString(values["id"]); err != nil {
			return ConversationPage{}, ErrResponse
		}

		if raw, ok := values["title"]; ok && !isNull(raw) {
			if conversation.Title, err = strictString(raw); err != nil {
				return ConversationPage{}, ErrResponse
			}
		}

		if conversation.CreatedAt, err = strictTime(values["created_at"]); err != nil {
			return ConversationPage{}, err
		}

		if conversation.LastTurnAt, err = strictTime(values["last_turn_at"]); err != nil {
			return ConversationPage{}, err
		}

		page.Conversations = append(page.Conversations, conversation)
	}

	if _, err := EncodeConversationPage(page); err != nil {
		return ConversationPage{}, ErrResponse
	}

	return page, nil
}

// EncodeConversationPage checks the page bounds before it leaves a service.
func EncodeConversationPage(page ConversationPage) ([]byte, error) {
	if len(page.Conversations) > MaxHistoryPage || page.NextOffset < 0 || page.NextOffset > MaxHistoryNextOffset {
		return nil, ErrResponse
	}

	if page.Conversations == nil {
		page.Conversations = []Conversation{}
	}

	for i, conversation := range page.Conversations {
		title := strings.TrimSpace(conversation.Title)
		if !ValidConversationID(conversation.ID) ||
			(title != "" && !plainLine(conversation.Title, MaxTitleRunes)) ||
			conversation.CreatedAt.IsZero() || conversation.LastTurnAt.IsZero() {
			return nil, ErrResponse
		}

		page.Conversations[i].Title = title
		page.Conversations[i].CreatedAt = conversation.CreatedAt.UTC()
		page.Conversations[i].LastTurnAt = conversation.LastTurnAt.UTC()
	}

	return boundedJSON(page)
}

// DecodeTurnPage strictly reads an upstream page of answered turns.
func DecodeTurnPage(body []byte) (TurnPage, error) {
	object, err := historyObject(body, "turns", "next_before")
	if err != nil {
		return TurnPage{}, err
	}

	var items []json.RawMessage
	if err := rawArray(object["turns"], &items); err != nil || len(items) > MaxHistoryPage {
		return TurnPage{}, ErrResponse
	}

	page := TurnPage{Turns: []Turn{}}
	if page.NextBefore, err = optionalCount(object, "next_before", MaxTurnSeq); err != nil {
		return TurnPage{}, err
	}

	for _, item := range items {
		turn, err := decodeTurn(item)
		if err != nil {
			return TurnPage{}, err
		}

		page.Turns = append(page.Turns, turn)
	}

	if _, err := EncodeTurnPage(page); err != nil {
		return TurnPage{}, ErrResponse
	}

	return page, nil
}

// EncodeTurnPage checks the page bounds and every turn's blocks before it leaves a service.
func EncodeTurnPage(page TurnPage) ([]byte, error) {
	if len(page.Turns) > MaxHistoryPage || page.NextBefore < 0 || page.NextBefore > MaxTurnSeq {
		return nil, ErrResponse
	}

	if page.Turns == nil {
		page.Turns = []Turn{}
	}

	for i, turn := range page.Turns {
		if turn.Seq < 1 || turn.Seq > MaxTurnSeq ||
			!utf8.ValidString(turn.Question) || strings.TrimSpace(turn.Question) == "" ||
			utf8.RuneCountInString(turn.Question) > MaxMessageRunes ||
			!utf8.ValidString(turn.Answer) || strings.TrimSpace(turn.Answer) == "" ||
			len(turn.Answer) > maxAnswerBytes ||
			turn.CreatedAt.IsZero() || (turn.AnsweredAt != nil && turn.AnsweredAt.IsZero()) ||
			checkBlocks(turn.BlocksVersion, turn.Blocks) != nil {
			return nil, ErrResponse
		}

		page.Turns[i].CreatedAt = turn.CreatedAt.UTC()
		if turn.AnsweredAt != nil {
			answered := turn.AnsweredAt.UTC()
			page.Turns[i].AnsweredAt = &answered
		}
	}

	return boundedJSON(page)
}

func decodeTurn(raw json.RawMessage) (Turn, error) {
	values, err := fields(raw, "seq", "question", "answer", "created_at", "answered_at", "blocks_version", "blocks")
	if err != nil {
		return Turn{}, ErrResponse
	}

	var turn Turn
	if turn.Seq, err = strictPositiveInt(values["seq"], MaxTurnSeq); err != nil {
		return Turn{}, ErrResponse
	}

	if turn.Question, err = strictString(values["question"]); err != nil {
		return Turn{}, ErrResponse
	}

	if turn.Answer, err = strictString(values["answer"]); err != nil {
		return Turn{}, ErrResponse
	}

	if turn.CreatedAt, err = strictTime(values["created_at"]); err != nil {
		return Turn{}, err
	}

	if raw, ok := values["answered_at"]; ok && !isNull(raw) {
		answered, err := strictTime(raw)
		if err != nil {
			return Turn{}, err
		}

		turn.AnsweredAt = &answered
	}

	if turn.BlocksVersion, turn.Blocks, err = decodeBlocks(values); err != nil {
		return Turn{}, ErrResponse
	}

	return turn, nil
}

func historyObject(body []byte, allowed ...string) (map[string]json.RawMessage, error) {
	if len(body) > MaxHistoryBytes || !utf8.Valid(body) || !json.Valid(body) || !validSurrogates(body) {
		return nil, ErrResponse
	}

	object, err := fields(body, allowed...)
	if err != nil {
		return nil, ErrResponse
	}

	return object, nil
}

func rawArray(raw json.RawMessage, target *[]json.RawMessage) error {
	raw = bytes.TrimSpace(raw)
	if len(raw) == 0 || raw[0] != '[' || json.Unmarshal(raw, target) != nil {
		return ErrResponse
	}

	return nil
}

// optionalCount reads an optional positive integer: absent and null mean 0 (none).
func optionalCount(object map[string]json.RawMessage, field string, max int) (int, error) {
	raw, ok := object[field]
	if !ok || isNull(raw) {
		return 0, nil
	}

	value, err := strictPositiveInt(raw, max)
	if err != nil {
		return 0, ErrResponse
	}

	return value, nil
}

// strictTime reads an RFC 3339 timestamp with a zone, as the agent writes it.
func strictTime(raw json.RawMessage) (time.Time, error) {
	text, err := strictString(raw)
	if err != nil || len(text) > maxTimeLength {
		return time.Time{}, ErrResponse
	}

	value, err := time.Parse(time.RFC3339Nano, text)
	if err != nil || value.IsZero() {
		return time.Time{}, ErrResponse
	}

	return value.UTC(), nil
}

// plainLine is nonblank single-line text without control characters.
func plainLine(value string, maxRunes int) bool {
	if !utf8.ValidString(value) || strings.TrimSpace(value) == "" || utf8.RuneCountInString(value) > maxRunes {
		return false
	}

	for _, r := range value {
		if unicode.IsControl(r) {
			return false
		}
	}

	return true
}

func boundedJSON(value any) ([]byte, error) {
	encoded, err := json.Marshal(value)
	if err != nil || len(encoded) > MaxHistoryBytes {
		return nil, ErrResponse
	}

	return encoded, nil
}
