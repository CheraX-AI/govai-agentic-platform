package config

import (
	"errors"
	"fmt"
	"io"
	"log/slog"
	"os"
)

// CitizenDetails holds the service token core-service sends to read a citizen's profile address and registered mobile; empty turns the route off.
type CitizenDetails struct {
	Token string
}

func (CitizenDetails) Format(w fmt.State, _ rune) {
	_, _ = io.WriteString(w, "[REDACTED citizen details configuration]")
}

func (CitizenDetails) LogValue() slog.Value {
	return slog.StringValue("[REDACTED citizen details configuration]")
}

func (CitizenDetails) MarshalJSON() ([]byte, error) {
	return []byte(`"[REDACTED citizen details configuration]"`), nil
}

var errCitizenDetails = errors.New("invalid citizen details configuration")

// LoadCitizenDetails reads AUTH_CITIZEN_DETAILS_TOKEN; unset leaves the internal route unmounted.
func LoadCitizenDetails() (CitizenDetails, error) {
	token := os.Getenv("AUTH_CITIZEN_DETAILS_TOKEN")
	if token == "" {
		return CitizenDetails{}, nil
	}

	if len(token) < 32 || len(token) > 256 {
		return CitizenDetails{}, errCitizenDetails
	}

	for _, c := range token {
		if c < 33 || c > 126 {
			return CitizenDetails{}, errCitizenDetails
		}
	}

	return CitizenDetails{Token: token}, nil
}
