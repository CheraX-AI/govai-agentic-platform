package chatcontract

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// blockFixture is one shared case; agent-service tests read the same files.
type blockFixture struct {
	Valid bool            `json:"valid"`
	Reply json.RawMessage `json:"reply"`
}

func loadBlockFixtures(t *testing.T) map[string]blockFixture {
	t.Helper()
	paths, err := filepath.Glob(filepath.Join("testdata", "blocks", "*.json"))
	if err != nil || len(paths) == 0 {
		t.Fatalf("no block fixtures: %v", err)
	}

	cases := map[string]blockFixture{}
	for _, path := range paths {
		data, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}

		var fixture blockFixture
		if err := json.Unmarshal(data, &fixture); err != nil {
			t.Fatalf("%s: %v", path, err)
		}

		cases[strings.TrimSuffix(filepath.Base(path), ".json")] = fixture
	}

	return cases
}

func TestBlockFixtures(t *testing.T) {
	for name, fixture := range loadBlockFixtures(t) {
		t.Run(name, func(t *testing.T) {
			if fixture.Valid != strings.HasPrefix(name, "valid_") {
				t.Fatalf("fixture name and valid flag disagree")
			}

			reply, err := DecodeReply(fixture.Reply)
			if !fixture.Valid {
				if err == nil {
					t.Fatalf("accepted an invalid reply")
				}

				return
			}

			if err != nil {
				t.Fatalf("rejected a valid reply: %v", err)
			}

			encoded, err := Encode(reply)
			if err != nil {
				t.Fatalf("cannot re-encode: %v", err)
			}

			again, err := DecodeReply(encoded)
			if err != nil || len(again.Blocks) != len(reply.Blocks) || again.BlocksVersion != reply.BlocksVersion {
				t.Fatalf("round trip changed the blocks: %v", err)
			}
		})
	}
}

func TestBlocksPassThroughUnchanged(t *testing.T) {
	body := `{"answer":"A","blocks_version":1,"blocks":[{"type":"steps","items":[{"text":"One"},{"title":"Two","text":"Do it"}]}]}`
	reply, err := DecodeReply([]byte(body))
	if err != nil {
		t.Fatal(err)
	}

	encoded, err := Encode(reply)
	if err != nil {
		t.Fatal(err)
	}

	want := `"blocks_version":1,"blocks":[{"type":"steps","items":[{"text":"One"},{"title":"Two","text":"Do it"}]}]`
	if !bytes.Contains(encoded, []byte(want)) {
		t.Fatalf("blocks changed: %s", encoded)
	}
}

func TestLegacyReplyHasNoBlockFields(t *testing.T) {
	encoded, err := Encode(Reply{Answer: "A"})
	if err != nil {
		t.Fatal(err)
	}

	if bytes.Contains(encoded, []byte("blocks")) {
		t.Fatalf("legacy reply gained block fields: %s", encoded)
	}
}

func TestBlocksRejectDuplicateKeysAndOddJSON(t *testing.T) {
	for name, blocks := range map[string]string{
		"duplicate key":        `[{"type":"text","text":"a","text":"b"}]`,
		"duplicate nested key": `[{"type":"steps","items":[{"text":"a","text":"b"}]}]`,
		"duplicate type":       `[{"type":"text","type":"notice","text":"a"}]`,
		"block not an object":  `["text"]`,
		"blocks not an array":  `{"type":"text","text":"a"}`,
		"too deep":             `[{"type":"text","text":"a","x":[[[[[[1]]]]]]}]`,
	} {
		t.Run(name, func(t *testing.T) {
			body := `{"answer":"A","blocks_version":1,"blocks":` + blocks + `}`
			if _, err := DecodeReply([]byte(body)); err == nil {
				t.Fatalf("accepted %s", body)
			}
		})
	}
}

func TestEncodeRejectsUncheckedBlocks(t *testing.T) {
	valid, err := ParseBlock([]byte(`{"type":"text","text":"a"}`))
	if err != nil {
		t.Fatal(err)
	}

	for name, reply := range map[string]Reply{
		"zero block":             {Answer: "A", BlocksVersion: 1, Blocks: []Block{{}}},
		"blocks without version": {Answer: "A", Blocks: []Block{valid}},
		"version without blocks": {Answer: "A", BlocksVersion: 1},
		"forged raw":             {Answer: "A", BlocksVersion: 1, Blocks: []Block{{kind: "text", raw: json.RawMessage(`{"type":"text","text":"<b>x</b>"}`)}}},
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := Encode(reply); err == nil {
				t.Fatalf("encoded an unchecked reply")
			}
		})
	}
}

func TestWholeReplyLimitIncludesBlocks(t *testing.T) {
	blocks := make([]string, MaxBlocks)
	for i := range blocks {
		blocks[i] = `{"type":"text","text":"` + strings.Repeat("අ", MaxBlockTextRunes) + `"}`
	}

	body := `{"answer":"A","blocks_version":1,"blocks":[` + strings.Join(blocks, ",") + `]}`
	if _, err := DecodeReply([]byte(body)); err == nil {
		t.Fatalf("accepted a reply over %d bytes", MaxResponseBytes)
	}
}

func TestStreamCompleteCarriesBlocks(t *testing.T) {
	stream := `{"v":1,"type":"text","text":"A"}` + "\n" +
		`{"v":1,"type":"complete","reply":{"answer":"A","blocks_version":1,"blocks":[{"type":"text","text":"A"}]}}` + "\n"
	reply, err := ReadStream(strings.NewReader(stream), nil)
	if err != nil || len(reply.Blocks) != 1 || reply.Blocks[0].Type() != "text" {
		t.Fatalf("blocks lost in the complete frame: %v", err)
	}
}
