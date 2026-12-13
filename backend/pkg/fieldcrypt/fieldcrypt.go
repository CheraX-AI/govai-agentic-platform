// Package fieldcrypt seals small values with AES-256-GCM under a rotatable key ring, bound to their place by AAD.
package fieldcrypt

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"crypto/subtle"
	"encoding/base64"
	"encoding/json"
	"errors"
	"strconv"
	"strings"
)

// Errors are generic and never hold values or key material.
var (
	ErrKey    = errors.New("invalid field encryption key configuration")
	ErrSealed = errors.New("sealed value cannot be opened")
)

const (
	keySize   = 32
	nonceSize = 12
	tagSize   = 16
)

// Ring holds the current key and the old keys that can still open values.
type Ring struct {
	current byte
	aeads   map[byte]cipher.AEAD
}

// NewRing builds a ring from key IDs (1-255) to 32-byte keys; keys must differ and currentID must exist.
func NewRing(currentID int, keys map[int][]byte) (*Ring, error) {
	if currentID < 1 || currentID > 255 || len(keys) == 0 {
		return nil, ErrKey
	}

	ring := &Ring{current: byte(currentID), aeads: map[byte]cipher.AEAD{}}
	copies := map[int][]byte{}

	for id, key := range keys {
		if id < 1 || id > 255 || len(key) != keySize {
			return nil, ErrKey
		}

		// No two IDs may share key bytes
		for otherID, other := range copies {
			if otherID != id && subtle.ConstantTimeCompare(other, key) == 1 {
				return nil, ErrKey
			}
		}

		copied := append([]byte(nil), key...)
		block, err := aes.NewCipher(copied)
		if err != nil {
			return nil, ErrKey
		}

		aead, err := cipher.NewGCM(block)
		if err != nil {
			return nil, ErrKey
		}

		copies[id] = copied
		ring.aeads[byte(id)] = aead
	}

	if _, ok := ring.aeads[ring.current]; !ok {
		return nil, ErrKey
	}

	return ring, nil
}

// ParseRing reads base64 keys and decimal IDs from configuration; oldKeys is "id:base64" entries separated by commas.
func ParseRing(currentKey, currentID, oldKeys string) (*Ring, error) {
	id, err := parseID(currentID)
	if err != nil {
		return nil, err
	}

	key, err := parseKey(currentKey)
	if err != nil {
		return nil, err
	}

	keys := map[int][]byte{id: key}

	if strings.TrimSpace(oldKeys) != "" {
		for _, entry := range strings.Split(oldKeys, ",") {
			idText, keyText, found := strings.Cut(strings.TrimSpace(entry), ":")
			if !found {
				return nil, ErrKey
			}

			oldID, err := parseID(idText)
			if err != nil {
				return nil, err
			}
			if _, duplicate := keys[oldID]; duplicate {
				return nil, ErrKey
			}

			oldKey, err := parseKey(keyText)
			if err != nil {
				return nil, err
			}

			keys[oldID] = oldKey
		}
	}

	return NewRing(id, keys)
}

// Seal encrypts under the current key as key_id || nonce || ciphertext || tag; aad binds the value to its place.
func (r *Ring) Seal(plaintext, aad []byte) ([]byte, error) {
	aead := r.aeads[r.current]

	nonce := make([]byte, nonceSize)
	if _, err := rand.Read(nonce); err != nil {
		return nil, ErrSealed
	}

	sealed := append([]byte{r.current}, nonce...)

	return aead.Seal(sealed, nonce, plaintext, aad), nil
}

// Open decrypts a sealed value with the key its ID names; any failure is ErrSealed.
func (r *Ring) Open(sealed, aad []byte) ([]byte, error) {
	if len(sealed) < 1+nonceSize+tagSize {
		return nil, ErrSealed
	}

	aead, ok := r.aeads[sealed[0]]
	if !ok {
		return nil, ErrSealed
	}

	plaintext, err := aead.Open(nil, sealed[1:1+nonceSize], sealed[1+nonceSize:], aad)
	if err != nil {
		return nil, ErrSealed
	}

	return plaintext, nil
}

// SealedWithCurrent reports whether a value was sealed with the current key, so old ones can be re-sealed.
func (r *Ring) SealedWithCurrent(sealed []byte) bool {
	return len(sealed) > 0 && sealed[0] == r.current
}

// AAD joins the parts of a value's place (table, column, owner) into additional authenticated data.
func AAD(parts ...string) []byte {
	encoded, _ := json.Marshal(parts)

	return encoded
}

func parseID(text string) (int, error) {
	// Plain decimal only: no sign, no leading zero
	if text == "" || text[0] == '0' || text[0] == '+' || text[0] == '-' {
		return 0, ErrKey
	}

	id, err := strconv.Atoi(text)
	if err != nil || id < 1 || id > 255 {
		return 0, ErrKey
	}

	return id, nil
}

func parseKey(text string) ([]byte, error) {
	key, err := base64.StdEncoding.DecodeString(text)
	if err != nil || len(key) != keySize {
		return nil, ErrKey
	}

	return key, nil
}
