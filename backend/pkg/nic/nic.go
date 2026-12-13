// Package nic parses Sri Lankan NIC numbers and reads the birth date and gender they encode.
package nic

import (
	"errors"
	"fmt"
	"io"
	"log/slog"
	"strconv"
	"time"
)

// ErrFormat is returned for text that is not a NIC number or has an impossible day code.
var ErrFormat = errors.New("invalid NIC format")

// Kinds of NIC number.
const (
	KindOld = "old"
	KindNew = "new"
)

const (
	femaleOffset = 500
	redacted     = "[REDACTED]"
)

// Number is a syntactically valid NIC. Syntax is not authenticity or ownership.
type Number struct{ original string }

// BirthParts is what the NIC encodes about the birth.
type BirthParts struct {
	YearDigits string // 4 digits (new) or the last 2 digits of the year (old)
	Month      time.Month
	Day        int
	Female     bool
}

// Parse accepts 12 ASCII digits, or 9 ASCII digits and a V or X suffix; it never trims or repairs.
func Parse(input string) (Number, error) {
	digits := len(input)
	if digits == 10 {
		switch input[9] {
		case 'v', 'V', 'x', 'X':
		default:
			return Number{}, ErrFormat
		}

		digits = 9
	} else if digits != 12 {
		return Number{}, ErrFormat
	}

	for i := 0; i < digits; i++ {
		if input[i] < '0' || input[i] > '9' {
			return Number{}, ErrFormat
		}
	}

	return Number{original: input}, nil
}

// Normalized upper-cases the old-format suffix; it is sensitive and must never be logged.
func (n Number) Normalized() string {
	if len(n.original) == 10 {
		last := n.original[9]
		if last == 'v' || last == 'x' {
			last -= 'a' - 'A'
		}

		return n.original[:9] + string(last)
	}

	return n.original
}

// RestrictedOriginal is for an access-restricted, encrypted adapter only.
func (n Number) RestrictedOriginal() string { return n.original }

// Kind is KindOld for the 9-digit format and KindNew for the 12-digit format.
func (n Number) Kind() string {
	if len(n.original) == 10 {
		return KindOld
	}

	return KindNew
}

// BirthParts reads the year digits, month, day and gender; day codes reserve 29 February every year.
func (n Number) BirthParts() (BirthParts, error) {
	if n.original == "" {
		return BirthParts{}, ErrFormat
	}

	// Split the year digits and the day code by format
	yearDigits, dayText := n.original[0:2], n.original[2:5]
	if n.Kind() == KindNew {
		yearDigits, dayText = n.original[0:4], n.original[4:7]
	}

	code, err := strconv.Atoi(dayText)
	if err != nil {
		return BirthParts{}, ErrFormat
	}

	// Day codes 1-366 are male, 501-866 are female
	female := false
	switch {
	case code >= 1 && code <= 366:
	case code >= femaleOffset+1 && code <= femaleOffset+366:
		female = true
		code -= femaleOffset
	default:
		return BirthParts{}, ErrFormat
	}

	// 2000 is a leap year, so day 60 is 29 February
	day := time.Date(2000, 1, 1, 0, 0, 0, 0, time.UTC).AddDate(0, 0, code-1)

	return BirthParts{YearDigits: yearDigits, Month: day.Month(), Day: day.Day(), Female: female}, nil
}

// MatchesBirthDate reports whether the date agrees with the NIC's year, month and day.
func (n Number) MatchesBirthDate(date time.Time) bool {
	parts, err := n.BirthParts()
	if err != nil {
		return false
	}

	year, err := strconv.Atoi(parts.YearDigits)
	if err != nil {
		return false
	}

	// An old number holds two year digits and never gets a century
	yearMatches := year == date.Year()
	if len(parts.YearDigits) == 2 {
		yearMatches = year == date.Year()%100
	}

	return yearMatches && parts.Month == date.Month() && parts.Day == date.Day()
}

// MatchesGender reports whether "male" or "female" agrees with the NIC's day code.
func (n Number) MatchesGender(gender string) bool {
	parts, err := n.BirthParts()
	if err != nil {
		return false
	}

	switch gender {
	case "female":
		return parts.Female
	case "male":
		return !parts.Female
	}

	return false
}

// Format hides the value when it is printed with fmt.
func (Number) Format(output fmt.State, _ rune) {
	_, _ = io.WriteString(output, redacted)
}

// MarshalJSON hides the value when it is converted to JSON.
func (Number) MarshalJSON() ([]byte, error) {
	return []byte(`"` + redacted + `"`), nil
}

// LogValue hides the value when it is written to a slog log.
func (Number) LogValue() slog.Value {
	return slog.StringValue(redacted)
}
