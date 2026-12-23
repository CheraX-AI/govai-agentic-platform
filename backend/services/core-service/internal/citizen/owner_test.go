package citizen

import (
	"bytes"
	"errors"
	"fmt"
	"log/slog"
	"strings"
	"testing"
)

func TestNewOwner(t *testing.T) {
	owner, err := NewOwner("https://issuer.example.test/realms/test", "subject-synthetic-1")
	if err != nil || owner.Subject != "subject-synthetic-1" {
		t.Fatalf("NewOwner() = %+v, %v", owner, err)
	}

	for name, args := range map[string][2]string{
		"empty issuer":  {"", "subject"},
		"empty subject": {"issuer", ""},
		"too long":      {"issuer", strings.Repeat("a", 256)},
		"space":         {"issuer", "sub ject"},
		"non-ascii":     {"issuer", "subj\u00e9ct"},
	} {
		if _, err := NewOwner(args[0], args[1]); !errors.Is(err, ErrOwner) {
			t.Errorf("%s: error = %v, want ErrOwner", name, err)
		}
	}

	if _, err := NewOwner("issuer", strings.Repeat("a", 255)); err != nil {
		t.Errorf("255 bytes must be accepted: %v", err)
	}
}

func TestOwnerIsRedactedInLogs(t *testing.T) {
	owner, _ := NewOwner("issuer-synthetic", "subject-synthetic")

	var logs bytes.Buffer
	slog.New(slog.NewJSONHandler(&logs, nil)).Info("check", "owner", owner)

	printed := fmt.Sprint(owner) + fmt.Sprintf("%v %+v %s", struct{ O Owner }{owner}, owner, owner)
	if strings.Contains(printed, "subject-synthetic") || !strings.Contains(printed, "[REDACTED]") {
		t.Errorf("fmt output = %s", printed)
	}

	if strings.Contains(logs.String(), "subject-synthetic") || !strings.Contains(logs.String(), "[REDACTED]") {
		t.Errorf("log output = %s", logs.String())
	}
}
