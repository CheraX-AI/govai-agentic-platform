package config

import (
	"fmt"
	"strings"
	"testing"
)

func TestCitizenDetailsToken(t *testing.T) {
	t.Setenv("AUTH_CITIZEN_DETAILS_TOKEN", "")
	if c, err := LoadCitizenDetails(); err != nil || c.Token != "" {
		t.Fatalf("unset: %v", err)
	}

	token := strings.Repeat("a", 40)
	t.Setenv("AUTH_CITIZEN_DETAILS_TOKEN", token)
	c, err := LoadCitizenDetails()
	if err != nil || c.Token != token {
		t.Fatalf("valid: %v", err)
	}

	if strings.Contains(fmt.Sprint(c), token) {
		t.Fatal("token printed")
	}

	for _, bad := range []string{"short", strings.Repeat("a", 40) + " x", strings.Repeat("a", 300)} {
		t.Setenv("AUTH_CITIZEN_DETAILS_TOKEN", bad)
		if _, err := LoadCitizenDetails(); err == nil {
			t.Fatalf("%q accepted", bad)
		}
	}
}
