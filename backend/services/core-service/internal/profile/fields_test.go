package profile

import (
	"reflect"
	"strings"
	"testing"
	"time"
)

var fieldsToday = time.Date(2026, 12, 13, 0, 0, 0, 0, time.UTC)

func TestSavedToProfile(t *testing.T) {
	for _, name := range []string{"nic_number", "full_name", "address_line_2", "registration_district"} {
		if !SavedToProfile(name) {
			t.Errorf("%s should be saved", name)
		}
	}
	for _, name := range []string{"date_of_issue", "certificate_number", "date_of_registration", "salary"} {
		if SavedToProfile(name) {
			t.Errorf("%s must not be saved", name)
		}
	}
}

func TestCheckValue(t *testing.T) {
	cases := []struct {
		name, value string
		want        bool
	}{
		{"nic_number", "199013700000", true},
		{"nic_number", "901370000v", true},
		{"nic_number", "199036700000", false},
		{"nic_number", "1990 1370 0000", false},
		{"date_of_birth", "1990-05-16", true},
		{"date_of_birth", "1899-12-31", false},
		{"date_of_birth", "2026-12-14", false},
		{"date_of_birth", "16/05/1990", false},
		{"gender", "male", true},
		{"gender", "M", false},
		{"full_name", "Test Citizen Sample", true},
		{"full_name", "Kumar\u00e1n O'Neil-Test", true},
		{"full_name", "A", false},
		{"full_name", "Test 123", false},
		{"full_name", "Test\x07Citizen", false},
		{"full_name", strings.Repeat("a", 151), false},
		{"place_of_birth", "Colombo 05", true},
		{"place_of_birth", "Colombo <5>", false},
		{"address_line_1", "No 12, Temple Road #2", true},
		{"address_line_1", "", false},
		{"date_of_issue", "2020-02-01", false},
	}

	for _, tc := range cases {
		if got := CheckValue(tc.name, tc.value, fieldsToday); got != tc.want {
			t.Errorf("CheckValue(%s, %q) = %v, want %v", tc.name, tc.value, got, tc.want)
		}
	}
}

func TestCheckProfileCrossChecks(t *testing.T) {
	field := func(value string) ProfileField { return ProfileField{Value: value} }

	good := map[string]ProfileField{"nic_number": field("199013700000"), "date_of_birth": field("1990-05-16"), "gender": field("male")}
	if bad := CheckProfile(good, []string{"nic_number", "date_of_birth", "gender"}, fieldsToday); len(bad) != 0 {
		t.Errorf("good profile flagged %v", bad)
	}

	wrongDate := map[string]ProfileField{"nic_number": field("199013700000"), "date_of_birth": field("1991-05-16")}
	if bad := CheckProfile(wrongDate, []string{"date_of_birth"}, fieldsToday); !reflect.DeepEqual(bad, []string{"date_of_birth", "nic_number"}) {
		t.Errorf("wrong date flagged %v", bad)
	}

	wrongGender := map[string]ProfileField{"nic_number": field("199013700000"), "gender": field("female")}
	if bad := CheckProfile(wrongGender, []string{"gender"}, fieldsToday); !reflect.DeepEqual(bad, []string{"gender", "nic_number"}) {
		t.Errorf("wrong gender flagged %v", bad)
	}

	// Values the citizen did not change are not re-checked
	if bad := CheckProfile(wrongDate, nil, fieldsToday); len(bad) != 0 {
		t.Errorf("unchanged mismatch flagged %v", bad)
	}
}
