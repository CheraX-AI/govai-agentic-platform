package chatcontract

import (
	"bytes"
	"strconv"
	"strings"
	"testing"
)

const historyTime = `"2026-11-22T09:00:00.123456Z"`

func conversationJSON(id, extra string) string {
	return `{"id":"` + id + `","title":"Passport renewal","created_at":` + historyTime + `,"last_turn_at":` + historyTime + extra + `}`
}

func turnJSON(seq int, extra string) string {
	return `{"seq":` + strconv.Itoa(seq) + `,"question":"Q?","answer":"A.","created_at":` + historyTime + `,"answered_at":` + historyTime + extra + `}`
}

func TestDecodeConversationPage(t *testing.T) {
	for name, tc := range map[string]struct {
		body  string
		count int
		next  int
	}{
		"empty":       {`{"conversations":[]}`, 0, 0},
		"null next":   {`{"conversations":[` + conversationJSON(conversationV4, "") + `],"next_offset":null}`, 1, 0},
		"next page":   {`{"conversations":[` + conversationJSON(conversationV4, "") + `],"next_offset":20}`, 1, 20},
		"null title":  {`{"conversations":[{"id":"` + conversationV7 + `","title":null,"created_at":` + historyTime + `,"last_turn_at":` + historyTime + `}]}`, 1, 0},
		"offset zone": {`{"conversations":[{"id":"` + conversationV7 + `","created_at":"2026-11-22T14:30:00+05:30","last_turn_at":"2026-11-22T14:30:00+05:30"}]}`, 1, 0},
	} {
		t.Run(name, func(t *testing.T) {
			page, err := DecodeConversationPage([]byte(tc.body))
			if err != nil {
				t.Fatalf("rejected: %v", err)
			}

			if len(page.Conversations) != tc.count || page.NextOffset != tc.next {
				t.Fatalf("got %+v", page)
			}

			encoded, err := EncodeConversationPage(page)
			if err != nil {
				t.Fatal(err)
			}

			if !bytes.Contains(encoded, []byte(`"conversations":[`)) || bytes.Contains(encoded, []byte("+05:30")) {
				t.Fatalf("not re-encoded in UTC: %s", encoded)
			}
		})
	}
}

func TestDecodeConversationPageRejects(t *testing.T) {
	many := make([]string, MaxHistoryPage+1)
	for i := range many {
		many[i] = conversationJSON(conversationV4, "")
	}

	for name, body := range map[string]string{
		"not an object":      `[]`,
		"missing list":       `{"next_offset":20}`,
		"unknown field":      `{"conversations":[],"owner":"x"}`,
		"unknown item field": `{"conversations":[` + conversationJSON(conversationV4, `,"owner_subject":"x"`) + `]}`,
		"duplicate field":    `{"conversations":[],"conversations":[]}`,
		"bad id":             `{"conversations":[` + conversationJSON("not-a-uuid", "") + `]}`,
		"uppercase id":       `{"conversations":[` + conversationJSON(strings.ToUpper(conversationV4), "") + `]}`,
		"too many":           `{"conversations":[` + strings.Join(many, ",") + `]}`,
		"offset too big":     `{"conversations":[],"next_offset":10051}`,
		"offset zero":        `{"conversations":[],"next_offset":0}`,
		"offset string":      `{"conversations":[],"next_offset":"20"}`,
		"no zone":            `{"conversations":[{"id":"` + conversationV4 + `","created_at":"2026-11-22T09:00:00","last_turn_at":` + historyTime + `}]}`,
		"title too long":     `{"conversations":[{"id":"` + conversationV4 + `","title":"` + strings.Repeat("t", MaxTitleRunes+1) + `","created_at":` + historyTime + `,"last_turn_at":` + historyTime + `}]}`,
		"title control":      `{"conversations":[{"id":"` + conversationV4 + `","title":"a\u0007","created_at":` + historyTime + `,"last_turn_at":` + historyTime + `}]}`,
		"trailing json":      `{"conversations":[]} {}`,
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := DecodeConversationPage([]byte(body)); err == nil {
				t.Fatalf("accepted %s", body)
			}
		})
	}
}

func TestDecodeTurnPage(t *testing.T) {
	blocks := `,"blocks_version":1,"blocks":[{"type":"text","text":"A."},{"type":"steps","items":[{"text":"One"}]}]`
	body := `{"turns":[` + turnJSON(1, "") + `,` + turnJSON(2, blocks) + `],"next_before":1}`
	page, err := DecodeTurnPage([]byte(body))
	if err != nil {
		t.Fatalf("rejected: %v", err)
	}

	if len(page.Turns) != 2 || page.NextBefore != 1 || len(page.Turns[1].Blocks) != 2 || page.Turns[0].Blocks != nil {
		t.Fatalf("got %+v", page)
	}

	encoded, err := EncodeTurnPage(page)
	if err != nil {
		t.Fatal(err)
	}

	if !bytes.Contains(encoded, []byte(`"blocks_version":1,"blocks":[{"type":"text","text":"A."}`)) {
		t.Fatalf("blocks not kept: %s", encoded)
	}
}

func TestDecodeTurnPageRejects(t *testing.T) {
	for name, body := range map[string]string{
		"missing turns":      `{"next_before":3}`,
		"seq zero":           `{"turns":[` + turnJSON(0, "") + `]}`,
		"seq too big":        `{"turns":[` + turnJSON(MaxTurnSeq+1, "") + `]}`,
		"turn_id leaked":     `{"turns":[` + turnJSON(1, `,"turn_id":"x"`) + `]}`,
		"empty answer":       `{"turns":[{"seq":1,"question":"Q","answer":" ","created_at":` + historyTime + `}]}`,
		"question too long":  `{"turns":[{"seq":1,"question":"` + strings.Repeat("q", MaxMessageRunes+1) + `","answer":"A","created_at":` + historyTime + `}]}`,
		"answer too long":    `{"turns":[{"seq":1,"question":"Q","answer":"` + strings.Repeat("a", 32<<10+1) + `","created_at":` + historyTime + `}]}`,
		"invalid block":      `{"turns":[` + turnJSON(1, `,"blocks_version":1,"blocks":[{"type":"html","text":"x"}]`) + `]}`,
		"blocks no version":  `{"turns":[` + turnJSON(1, `,"blocks":[{"type":"text","text":"x"}]`) + `]}`,
		"next_before string": `{"turns":[],"next_before":"3"}`,
		"over size limit":    `{"turns":[],"pad":"` + strings.Repeat("x", MaxHistoryBytes) + `"}`,
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := DecodeTurnPage([]byte(body)); err == nil {
				t.Fatalf("accepted")
			}
		})
	}
}

func TestEncodeTurnPageBoundsSize(t *testing.T) {
	turns := make([]Turn, MaxHistoryPage)
	page, _ := DecodeTurnPage([]byte(`{"turns":[` + turnJSON(1, "") + `]}`))
	for i := range turns {
		turns[i] = page.Turns[0]
		turns[i].Answer = strings.Repeat("a", 32<<10)
	}

	if _, err := EncodeTurnPage(TurnPage{Turns: turns}); err == nil {
		t.Fatalf("encoded a page over %d bytes", MaxHistoryBytes)
	}
}
