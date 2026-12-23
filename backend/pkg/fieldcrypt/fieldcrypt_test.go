package fieldcrypt

import (
	"bytes"
	"encoding/base64"
	"errors"
	"strings"
	"testing"
)

func keyOf(fill byte) []byte { return bytes.Repeat([]byte{fill}, 32) }

func encode(fill byte) string { return base64.StdEncoding.EncodeToString(keyOf(fill)) }

func newRing(t *testing.T) *Ring {
	t.Helper()

	ring, err := NewRing(2, map[int][]byte{1: keyOf(1), 2: keyOf(2)})
	if err != nil {
		t.Fatal(err)
	}

	return ring
}

func TestRoundTrip(t *testing.T) {
	ring := newRing(t)
	aad := AAD("table", "column", "owner")

	for _, plain := range [][]byte{[]byte("synthetic value"), {}} {
		sealed, err := ring.Seal(plain, aad)
		if err != nil {
			t.Fatal(err)
		}

		opened, err := ring.Open(sealed, aad)
		if err != nil || !bytes.Equal(opened, plain) {
			t.Fatalf("Open() = %q, %v", opened, err)
		}
	}
}

func TestNonceIsFresh(t *testing.T) {
	ring := newRing(t)

	first, _ := ring.Seal([]byte("x"), nil)
	second, _ := ring.Seal([]byte("x"), nil)

	if bytes.Equal(first, second) {
		t.Error("two seals of one value must differ")
	}
}

func TestWrongAAD(t *testing.T) {
	ring := newRing(t)
	sealed, _ := ring.Seal([]byte("x"), AAD("a"))

	if _, err := ring.Open(sealed, AAD("b")); !errors.Is(err, ErrSealed) {
		t.Errorf("Open() error = %v, want ErrSealed", err)
	}
}

func TestTamperedByte(t *testing.T) {
	ring := newRing(t)
	sealed, _ := ring.Seal([]byte("synthetic"), nil)

	// id, nonce, body, tag
	for _, position := range []int{0, 1, 13, len(sealed) - 1} {
		tampered := append([]byte(nil), sealed...)
		tampered[position] ^= 0x01

		if _, err := ring.Open(tampered, nil); !errors.Is(err, ErrSealed) {
			t.Errorf("position %d: error = %v, want ErrSealed", position, err)
		}
	}
}

func TestOldKeyOpens(t *testing.T) {
	oldRing, _ := NewRing(1, map[int][]byte{1: keyOf(1)})
	sealed, _ := oldRing.Seal([]byte("x"), nil)
	ring := newRing(t)

	if opened, err := ring.Open(sealed, nil); err != nil || string(opened) != "x" {
		t.Fatalf("Open() = %q, %v", opened, err)
	}
	if ring.SealedWithCurrent(sealed) {
		t.Error("an old-key value is not sealed with the current key")
	}

	fresh, _ := ring.Seal([]byte("x"), nil)
	if !ring.SealedWithCurrent(fresh) {
		t.Error("a fresh value is sealed with the current key")
	}
}

func TestUnknownKeyID(t *testing.T) {
	ring := newRing(t)
	sealed, _ := ring.Seal([]byte("x"), nil)
	sealed[0] = 9

	if _, err := ring.Open(sealed, nil); !errors.Is(err, ErrSealed) {
		t.Errorf("Open() error = %v, want ErrSealed", err)
	}
}

func TestShortInput(t *testing.T) {
	ring := newRing(t)

	for _, input := range [][]byte{nil, {2}, bytes.Repeat([]byte{2}, 28)} {
		if _, err := ring.Open(input, nil); !errors.Is(err, ErrSealed) {
			t.Errorf("Open(%d bytes) error = %v, want ErrSealed", len(input), err)
		}
	}
}

func TestParseRingErrors(t *testing.T) {
	short := base64.StdEncoding.EncodeToString(bytes.Repeat([]byte{3}, 31))

	cases := []struct{ name, key, id, old string }{
		{"bad base64", "not base64!", "1", ""},
		{"31-byte key", short, "1", ""},
		{"id 0", encode(1), "0", ""},
		{"id 256", encode(1), "256", ""},
		{"leading zero", encode(1), "01", ""},
		{"duplicate old id", encode(1), "1", "2:" + encode(2) + ",2:" + encode(3)},
		{"old key equals current", encode(1), "1", "2:" + encode(1)},
		{"old id equals current", encode(1), "1", "1:" + encode(2)},
	}

	for _, tc := range cases {
		if _, err := ParseRing(tc.key, tc.id, tc.old); !errors.Is(err, ErrKey) {
			t.Errorf("%s: error = %v, want ErrKey", tc.name, err)
		}
	}

	if _, err := ParseRing(encode(2), "2", " 1:"+encode(1)+" , 3:"+encode(3)+" "); err != nil {
		t.Errorf("valid ring with old keys: %v", err)
	}
}

func TestErrorsHoldNoKey(t *testing.T) {
	_, err := ParseRing(encode(1), "0", "")
	if err == nil || strings.Contains(err.Error(), encode(1)) {
		t.Errorf("error must exist and hold no key: %v", err)
	}

	_, err = ParseRing(encode(1), "1", "2:"+encode(1))
	if err == nil || strings.Contains(err.Error(), encode(1)) {
		t.Errorf("error must exist and hold no key: %v", err)
	}
}
