package config

import (
	"encoding/base64"
	"testing"
	"time"
)

func TestDatabaseKeys(t *testing.T) {
	t.Setenv("DATABASE_URL", "")
	if _, e := LoadDatabase(); e != nil {
		t.Fatal(e)
	}

	t.Setenv("DATABASE_URL", "postgres://app@127.0.0.1/db?sslmode=disable")
	t.Setenv("PROFILE_DATA_KEY", "")
	if _, e := LoadDatabase(); e == nil {
		t.Fatal("missing key accepted")
	}

	t.Setenv("PROFILE_DATA_KEY", base64.StdEncoding.EncodeToString(make([]byte, 32)))
	t.Setenv("NIC_INDEX_KEY", "bad")
	if _, e := LoadDatabase(); e == nil {
		t.Fatal("invalid index key accepted")
	}

	t.Setenv("NIC_INDEX_KEY", base64.StdEncoding.EncodeToString(make([]byte, 32)))
	if _, e := LoadDatabase(); e != nil {
		t.Fatal(e)
	} // Separate-key enforcement is in NewStore.
}

func TestDatabaseCheckTimeout(t *testing.T) {
	t.Setenv("DATABASE_URL", "postgres://app@127.0.0.1/db?sslmode=disable")
	t.Setenv("PROFILE_DATA_KEY", base64.StdEncoding.EncodeToString(make([]byte, 32)))
	t.Setenv("NIC_INDEX_KEY", base64.StdEncoding.EncodeToString(make([]byte, 32)))

	// Unset keeps the built-in limits
	t.Setenv("AUTH_DB_CHECK_TIMEOUT", "")
	if c, e := LoadDatabase(); e != nil || c.CheckTimeout != 0 {
		t.Fatalf("unset: %v %v", c.CheckTimeout, e)
	}

	t.Setenv("AUTH_DB_CHECK_TIMEOUT", "6s")
	if c, e := LoadDatabase(); e != nil || c.CheckTimeout != 6*time.Second {
		t.Fatalf("6s: %v %v", c.CheckTimeout, e)
	}

	for _, bad := range []string{"soon", "500ms", "31s", "-2s"} {
		t.Setenv("AUTH_DB_CHECK_TIMEOUT", bad)
		if _, e := LoadDatabase(); e == nil {
			t.Fatalf("%q accepted", bad)
		}
	}
}
