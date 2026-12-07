package chatcontract

import (
	"bytes"
	"encoding/json"
	"unicode/utf8"
)

// BlocksVersion is the only structured blocks format; a reply with blocks must name it.
const BlocksVersion = 1

const (
	MaxBlocks          = 12
	MaxBlockItems      = 20
	MaxBlockTextRunes  = 2000
	MaxBlockLabelRunes = 300
	MaxBlockURLBytes   = 2048
	MinClarifyOptions  = 2
	MaxClarifyOptions  = 6
	MaxFollowUps       = 4
	maxBlockDepth      = 6
)

// Block is one validated structured block of a reply; it keeps its canonical JSON.
type Block struct {
	kind string
	raw  json.RawMessage
}

func (b Block) Type() string { return b.kind }

// MarshalJSON writes the canonical JSON; a zero Block cannot be encoded.
func (b Block) MarshalJSON() ([]byte, error) {
	if len(b.raw) == 0 {
		return nil, ErrResponse
	}

	return b.raw, nil
}

// ParseBlock validates one block object and returns its canonical form.
func ParseBlock(raw []byte) (Block, error) {
	if !utf8.Valid(raw) || !json.Valid(raw) || !validSurrogates(raw) || !strictKeys(raw) {
		return Block{}, ErrResponse
	}

	var head struct {
		Type string `json:"type"`
	}

	if json.Unmarshal(raw, &head) != nil {
		return Block{}, ErrResponse
	}

	value, ok := blockShapes[head.Type]
	if !ok {
		return Block{}, ErrResponse
	}

	target := value()
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(target) != nil || target.check() != nil {
		return Block{}, ErrResponse
	}

	canonical, err := json.Marshal(target)
	if err != nil {
		return Block{}, ErrResponse
	}

	return Block{kind: head.Type, raw: canonical}, nil
}

// decodeBlocks reads the optional blocks and blocks_version pair: both or neither.
func decodeBlocks(object map[string]json.RawMessage) (int, []Block, error) {
	rawVersion, hasVersion := object["blocks_version"]
	rawBlocks, hasBlocks := object["blocks"]
	if hasVersion && isNull(rawVersion) {
		hasVersion = false
	}

	if hasBlocks && isNull(rawBlocks) {
		hasBlocks = false
	}

	if !hasVersion && !hasBlocks {
		return 0, nil, nil
	}

	if !hasVersion || !hasBlocks || string(bytes.TrimSpace(rawVersion)) != "1" {
		return 0, nil, ErrResponse
	}

	var items []json.RawMessage
	rawBlocks = bytes.TrimSpace(rawBlocks)
	if len(rawBlocks) == 0 || rawBlocks[0] != '[' || json.Unmarshal(rawBlocks, &items) != nil ||
		len(items) == 0 || len(items) > MaxBlocks {
		return 0, nil, ErrResponse
	}

	blocks := make([]Block, 0, len(items))
	for _, item := range items {
		block, err := ParseBlock(item)
		if err != nil {
			return 0, nil, err
		}

		blocks = append(blocks, block)
	}

	return BlocksVersion, blocks, nil
}

// checkBlocks re-validates blocks before encoding, so only checked blocks leave a service.
func checkBlocks(version int, blocks []Block) error {
	if len(blocks) == 0 {
		if version != 0 {
			return ErrResponse
		}

		return nil
	}

	if version != BlocksVersion || len(blocks) > MaxBlocks {
		return ErrResponse
	}

	for _, block := range blocks {
		checked, err := ParseBlock(block.raw)
		if err != nil || !bytes.Equal(checked.raw, block.raw) {
			return ErrResponse
		}
	}

	return nil
}

// strictKeys rejects duplicate keys and keys that are not lowercase snake_case, at any depth.
func strictKeys(raw []byte) bool {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()

	return walkKeys(decoder, 0) == nil
}

func walkKeys(decoder *json.Decoder, depth int) error {
	token, err := decoder.Token()
	if err != nil {
		return err
	}

	delim, ok := token.(json.Delim)
	if !ok {
		return nil
	}

	if depth >= maxBlockDepth {
		return ErrResponse
	}

	seen := map[string]bool{}
	for decoder.More() {
		if delim == '{' {
			key, err := decoder.Token()
			name, ok := key.(string)
			if err != nil || !ok || seen[name] || !snakeKey(name) {
				return ErrResponse
			}

			seen[name] = true
		}

		if err := walkKeys(decoder, depth+1); err != nil {
			return err
		}
	}

	_, err = decoder.Token()
	return err
}

func snakeKey(name string) bool {
	if name == "" || len(name) > 32 {
		return false
	}

	for _, c := range name {
		if (c < 'a' || c > 'z') && c != '_' {
			return false
		}
	}

	return true
}
