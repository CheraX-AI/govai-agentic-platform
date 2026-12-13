package profile

import (
	"sort"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/nic"
)

const (
	maxFieldRunes = 150
	minYear       = 1900
)

// profileFields are the fields the profile keeps (name -> kind). Document-only fields
// (date_of_issue, certificate_number, date_of_registration) are shown in review but never saved.
var profileFields = map[string]string{
	"nic_number": "nic", "full_name": "name", "date_of_birth": "date", "gender": "gender",
	"place_of_birth": "place", "address_line_1": "address", "address_line_2": "address",
	"father_full_name": "name", "mother_full_name": "name", "registration_district": "place",
}

// InvalidFieldsError names the fields that failed a check; it holds no values.
type InvalidFieldsError struct{ Fields []string }

func (e *InvalidFieldsError) Error() string { return "invalid profile fields" }

// SavedToProfile reports whether a candidate field is kept in the profile.
func SavedToProfile(name string) bool {
	_, ok := profileFields[name]
	return ok
}

// CheckValue reports whether a trimmed value is acceptable for a profile field.
func CheckValue(name, value string, today time.Time) bool {
	kind, ok := profileFields[name]
	if !ok || !utf8.ValidString(value) || hasControl(value) {
		return false
	}

	switch kind {
	case "nic":
		number, err := nic.Parse(value)
		if err != nil {
			return false
		}

		// An impossible day code is a misread, not a NIC
		_, err = number.BirthParts()

		return err == nil
	case "date":
		date, err := time.Parse("2006-01-02", value)
		return err == nil && date.Year() >= minYear && !date.After(today)
	case "gender":
		return value == "male" || value == "female"
	case "name":
		return nameValid(value)
	case "place", "address":
		return placeValid(value)
	}

	return false
}

// CheckProfile returns the sorted names that fail: changed fields with a bad value, and NIC
// cross-checks against the date of birth and gender (the rule auth-service applies).
// Every write path for profile fields, including a future citizen_input one, must call it with its changed names.
func CheckProfile(fields map[string]ProfileField, changed []string, today time.Time) []string {
	bad := map[string]bool{}
	isChanged := map[string]bool{}

	for _, name := range changed {
		isChanged[name] = true
		if !CheckValue(name, fields[name].Value, today) {
			bad[name] = true
		}
	}

	number, err := nic.Parse(fields["nic_number"].Value)
	if err == nil {
		if birth, err := time.Parse("2006-01-02", fields["date_of_birth"].Value); err == nil &&
			(isChanged["nic_number"] || isChanged["date_of_birth"]) && !number.MatchesBirthDate(birth) {
			bad["nic_number"], bad["date_of_birth"] = true, true
		}

		if gender := fields["gender"].Value; gender != "" &&
			(isChanged["nic_number"] || isChanged["gender"]) && !number.MatchesGender(gender) {
			bad["nic_number"], bad["gender"] = true, true
		}
	}

	names := make([]string, 0, len(bad))
	for name := range bad {
		names = append(names, name)
	}
	sort.Strings(names)

	return names
}

func hasControl(value string) bool {
	for _, r := range value {
		if unicode.IsControl(r) {
			return true
		}
	}

	return false
}

func nameValid(value string) bool {
	count, letters := utf8.RuneCountInString(value), 0
	if count < 2 || count > maxFieldRunes {
		return false
	}

	for _, r := range value {
		switch {
		case unicode.IsLetter(r):
			letters++
		case r == ' ' || r == '.' || r == '\'' || r == '-':
		default:
			return false
		}
	}

	return letters >= 2
}

func placeValid(value string) bool {
	count := utf8.RuneCountInString(value)
	if count < 1 || count > maxFieldRunes {
		return false
	}

	for _, r := range value {
		if !unicode.IsLetter(r) && !unicode.IsDigit(r) && !containsRune(" .,'-/()#", r) {
			return false
		}
	}

	return true
}

func containsRune(set string, r rune) bool {
	for _, c := range set {
		if c == r {
			return true
		}
	}

	return false
}
