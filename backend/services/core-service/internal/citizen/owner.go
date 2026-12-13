// Package citizen holds value types shared by core-service modules.
package citizen

import (
	"errors"
	"fmt"
	"io"
	"log/slog"
)

// ErrOwner is returned for an issuer or subject that cannot own data.
var ErrOwner = errors.New("invalid citizen owner")

// Owner is the verified Keycloak issuer and subject that own a citizen's data.
type Owner struct{ Issuer, Subject string }

// NewOwner accepts an issuer and subject of 1-255 printable ASCII bytes with no spaces.
func NewOwner(issuer, subject string) (Owner, error) {
	if !valid(issuer) || !valid(subject) {
		return Owner{}, ErrOwner
	}

	return Owner{Issuer: issuer, Subject: subject}, nil
}

// Format hides the owner when it is printed with fmt, also inside a struct.
func (Owner) Format(output fmt.State, _ rune) {
	_, _ = io.WriteString(output, "[REDACTED]")
}

// LogValue hides the owner when it is written to a slog log.
func (Owner) LogValue() slog.Value {
	return slog.StringValue("[REDACTED]")
}

func valid(text string) bool {
	if len(text) < 1 || len(text) > 255 {
		return false
	}

	for i := 0; i < len(text); i++ {
		if text[i] < 33 || text[i] > 126 {
			return false
		}
	}

	return true
}
