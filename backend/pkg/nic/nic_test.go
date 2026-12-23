package nic

import (
	"bytes"
	"encoding/json"
	"fmt"
	"log/slog"
	"os"
	"strings"
	"testing"
	"time"
)

const (
	newNIC       = "199013700000"
	newNICFemale = "199063700000"
	oldNIC       = "901370000V"
)

type nicCase struct {
	Input      string `json:"input"`
	Valid      bool   `json:"valid"`
	Kind       string `json:"kind"`
	Month      int    `json:"month"`
	Day        int    `json:"day"`
	Female     bool   `json:"female"`
	BirthError bool   `json:"birth_error"`
}

func mustParse(t *testing.T, input string) Number {
	t.Helper()

	number, err := Parse(input)
	if err != nil {
		t.Fatalf("Parse() error = %v", err)
	}

	return number
}

func TestCases(t *testing.T) {
	data, err := os.ReadFile("testdata/nic_cases.json")
	if err != nil {
		t.Fatal(err)
	}

	var cases []nicCase
	if err := json.Unmarshal(data, &cases); err != nil {
		t.Fatal(err)
	}

	for _, tc := range cases {
		number, err := Parse(tc.Input)
		if tc.Valid != (err == nil) {
			t.Errorf("Parse(case %q) valid = %v, want %v", tc.Kind, err == nil, tc.Valid)
			continue
		}
		if !tc.Valid {
			continue
		}

		if number.Kind() != tc.Kind {
			t.Errorf("Kind() = %q, want %q", number.Kind(), tc.Kind)
		}

		parts, err := number.BirthParts()
		if tc.BirthError {
			if err != ErrFormat {
				t.Errorf("BirthParts() error = %v, want ErrFormat", err)
			}
			continue
		}
		if err != nil {
			t.Errorf("BirthParts() error = %v", err)
			continue
		}
		if int(parts.Month) != tc.Month || parts.Day != tc.Day || parts.Female != tc.Female {
			t.Errorf("BirthParts() = %d/%d female=%v, want %d/%d female=%v", parts.Month, parts.Day, parts.Female, tc.Month, tc.Day, tc.Female)
		}
	}
}

func TestNormalizedUppercasesSuffix(t *testing.T) {
	if got := mustParse(t, "901370000v").Normalized(); got != oldNIC {
		t.Errorf("Normalized() = %q, want %q", got, oldNIC)
	}
	if got := mustParse(t, "901370000x").Normalized(); got != "901370000X" {
		t.Errorf("Normalized() = %q", got)
	}
	if got := mustParse(t, newNIC).Normalized(); got != newNIC {
		t.Errorf("Normalized() = %q", got)
	}
}

func TestMatchesBirthDate(t *testing.T) {
	day := func(year, month, date int) time.Time {
		return time.Date(year, time.Month(month), date, 0, 0, 0, 0, time.UTC)
	}

	checks := []struct {
		name  string
		input string
		date  time.Time
		want  bool
	}{
		{"new exact", newNIC, day(1990, 5, 16), true},
		{"new wrong year", newNIC, day(1991, 5, 16), false},
		{"wrong day", newNIC, day(1990, 5, 17), false},
		{"old 1990", oldNIC, day(1990, 5, 16), true},
		{"old 2090 has no century", oldNIC, day(2090, 5, 16), true},
		{"old wrong day", oldNIC, day(1990, 5, 17), false},
	}

	for _, check := range checks {
		if got := mustParse(t, check.input).MatchesBirthDate(check.date); got != check.want {
			t.Errorf("%s: got %v, want %v", check.name, got, check.want)
		}
	}

	if mustParse(t, "199000000000").MatchesBirthDate(day(1990, 1, 1)) {
		t.Error("an impossible day code must not match")
	}
}

func TestMatchesGender(t *testing.T) {
	male := mustParse(t, newNIC)
	female := mustParse(t, newNICFemale)

	if !male.MatchesGender("male") || male.MatchesGender("female") {
		t.Error("male NIC gender wrong")
	}
	if !female.MatchesGender("female") || female.MatchesGender("male") {
		t.Error("female NIC gender wrong")
	}
	if male.MatchesGender("other") || male.MatchesGender("") {
		t.Error("an unknown gender must not match")
	}
}

func TestRedaction(t *testing.T) {
	number := mustParse(t, newNIC)

	encoded, err := json.Marshal(number)
	if err != nil {
		t.Fatal(err)
	}

	var logs bytes.Buffer
	slog.New(slog.NewJSONHandler(&logs, nil)).Info("check", "nic", number)

	for name, text := range map[string]string{
		"fmt":  fmt.Sprint(number) + fmt.Sprintf("%v %+v %s", number, number, number),
		"json": string(encoded),
		"slog": logs.String(),
	} {
		if strings.Contains(text, "1990") || strings.Contains(text, "13700000") {
			t.Errorf("%s output holds the NIC digits", name)
		}
	}
}
