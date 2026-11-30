package websession

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/auth-service/internal/features/login"
)

func idleSession(t *testing.T) (*Service, *dependencies, Started, *time.Time) {
	t.Helper()
	clock := time.Now().Truncate(time.Second)
	d := &dependencies{now: func() time.Time { return clock }}
	s, err := New(d, d, d, d, d, 8*time.Hour, 30*time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	s.now = d.now
	r, _ := login.Parse(strings.NewReader(`{"email":"synthetic@example.test","password":"synthetic-password"}`))
	started, err := s.Start(context.Background(), r)
	if err != nil {
		t.Fatal(err)
	}
	return s, d, started, &clock
}

func TestBackgroundRefreshDoesNotExtendIdle(t *testing.T) {
	s, d, started, clock := idleSession(t)
	initialActivity := d.snap.Credentials.LastActivity
	for i := 0; i < 7; i++ {
		*clock = clock.Add(4 * time.Minute)
		if err := s.Refresh(context.Background(), started.Cookie, started.CSRF); err != nil {
			t.Fatal(err)
		}
		if d.snap.Credentials.LastActivity != initialActivity {
			t.Fatal("background refresh counted as activity")
		}
	}
	*clock = clock.Add(2 * time.Minute)
	calls := d.refreshes
	if err := s.Refresh(context.Background(), started.Cookie, started.CSRF); err != ErrDenied || d.refreshes != calls {
		t.Fatal("idle boundary refreshed provider credentials")
	}
	if _, _, err := s.Check(context.Background(), started.Cookie); err != ErrDenied {
		t.Fatal("idle session authorized")
	}
	if err := s.Activity(context.Background(), started.Cookie, started.CSRF); err != ErrDenied {
		t.Fatal("heartbeat revived idle session")
	}
	if _, err := s.CSRF(context.Background(), started.Cookie); err != nil {
		t.Fatal("expired session cannot obtain logout CSRF")
	}
	if err := s.End(context.Background(), started.Cookie, started.CSRF); err != nil || !d.ended {
		t.Fatal("idle session could not be ended")
	}
}

func TestUserActivityExtendsIdleButNotEightHourMaximum(t *testing.T) {
	s, d, started, clock := idleSession(t)
	absolute := started.Expires
	if !absolute.Equal(clock.Add(8 * time.Hour)) {
		t.Fatal("maximum capped by initial refresh-token lifetime")
	}
	for i := 0; i < 23; i++ {
		*clock = clock.Add(20 * time.Minute)
		if err := s.Activity(context.Background(), started.Cookie, started.CSRF); err != nil {
			t.Fatal(err)
		}
		identity, _, err := s.Check(context.Background(), started.Cookie)
		if err != nil || !identity.Expires.Equal(absolute) || !identity.IdleExpires.After(*clock) {
			t.Fatal("active user lost access or absolute expiry moved")
		}
	}
	*clock = absolute
	calls := d.refreshes
	if err := s.Activity(context.Background(), started.Cookie, started.CSRF); err != ErrDenied || d.refreshes != calls {
		t.Fatal("activity extended absolute expiry")
	}
}

func TestActivityDoesNotBypassCSRFOrRevocation(t *testing.T) {
	s, d, started, _ := idleSession(t)
	before := d.snap.Credentials.LastActivity
	if err := s.Activity(context.Background(), started.Cookie, "wrong"); err != ErrDenied || d.refreshes != 0 || d.snap.Credentials.LastActivity != before {
		t.Fatal("invalid CSRF extended session")
	}
	d.ended = true
	if err := s.Activity(context.Background(), started.Cookie, started.CSRF); err != ErrDenied || d.refreshes != 0 {
		t.Fatal("revoked session revived")
	}
}

func TestSlowHeartbeatCannotReviveExpiredSession(t *testing.T) {
	s, d, started, clock := idleSession(t)
	*clock = clock.Add(30*time.Minute - time.Second)
	d.onRefresh = func() { *clock = clock.Add(2 * time.Second) }
	before := d.snap.Credentials.LastActivity
	if err := s.Activity(context.Background(), started.Cookie, started.CSRF); err != ErrDenied || d.snap.Credentials.LastActivity != before {
		t.Fatal("slow provider response revived an idle session")
	}
}

func TestLegacySessionRequiresLoginButCanLogout(t *testing.T) {
	s, d, started, _ := idleSession(t)
	d.snap.Credentials.LastActivity = 0
	if _, _, err := s.Check(context.Background(), started.Cookie); err != ErrDenied {
		t.Fatal("legacy session authorized without activity timestamp")
	}
	if err := s.Activity(context.Background(), started.Cookie, started.CSRF); err != ErrDenied {
		t.Fatal("legacy session silently upgraded")
	}
	if _, err := s.CSRF(context.Background(), started.Cookie); err != nil {
		t.Fatal("legacy logout CSRF unavailable")
	}
	if err := s.End(context.Background(), started.Cookie, started.CSRF); err != nil {
		t.Fatal(err)
	}
}
