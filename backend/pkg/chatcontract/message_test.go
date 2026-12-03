package chatcontract

import (
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"
)

const messageV4 = "8d0c5a8e-2f4b-4c1a-9e3d-7b6a5f4e3d2c"

func TestParseMessageID(t *testing.T) {
	q, err := Parse(strings.NewReader(`{"message":"Hi?","conversation_id":"` + conversationV4 + `","message_id":"` + messageV4 + `"}`))
	if err != nil || q.MessageID() != messageV4 || q.ConversationID() != conversationV4 {
		t.Fatalf("message_id not read: %v", err)
	}

	q, err = Parse(strings.NewReader(`{"message":"Hi?"}`))
	if err != nil || q.MessageID() != "" {
		t.Fatal("absent message_id must be empty")
	}
}

func TestParseRejectsMalformedMessageID(t *testing.T) {
	for name, id := range malformedConversationIDs {
		body, _ := json.Marshal(map[string]string{"message": "Hi?", "message_id": id})
		if _, err := Parse(strings.NewReader(string(body))); !errors.Is(err, ErrInvalidMessageID) || !errors.Is(err, ErrInvalid) {
			t.Fatalf("%s: got %v", name, err)
		}
	}

	if _, err := Parse(strings.NewReader(`{"message":"Hi?","message_id":null}`)); !errors.Is(err, ErrInvalid) {
		t.Fatal("null message_id accepted")
	}
}

// The same file is read by agent-service's tests, so the limit cannot drift between them.
func TestMessageLimitMatchesSharedTestdata(t *testing.T) {
	data, err := os.ReadFile("testdata/message_limit.json")
	if err != nil {
		t.Fatal(err)
	}

	var limit struct {
		MaxMessageRunes int `json:"max_message_runes"`
	}
	if err := json.Unmarshal(data, &limit); err != nil || limit.MaxMessageRunes != MaxMessageRunes {
		t.Fatalf("testdata limit %d, contract %d", limit.MaxMessageRunes, MaxMessageRunes)
	}

	exact, _ := json.Marshal(map[string]string{"message": strings.Repeat("ක", MaxMessageRunes)})
	if _, err := Parse(strings.NewReader(string(exact))); err != nil {
		t.Fatal("message at the limit rejected")
	}
}
