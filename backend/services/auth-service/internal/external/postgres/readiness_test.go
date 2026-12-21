package postgres

import (
	"testing"
	"time"
)

func TestCheckTimeoutOnlyRaisesTheLimit(t *testing.T) {
	t.Cleanup(func() { SetCheckTimeout(0) })

	if got := checkTimeout(2 * time.Second); got != 2*time.Second {
		t.Fatalf("unset: %v", got)
	}

	SetCheckTimeout(6 * time.Second)
	if got := checkTimeout(2 * time.Second); got != 6*time.Second {
		t.Fatalf("raised: %v", got)
	}

	SetCheckTimeout(time.Second)
	if got := checkTimeout(3 * time.Second); got != 3*time.Second {
		t.Fatalf("a shorter setting must not lower the limit: %v", got)
	}
}
