package config

import "testing"

func TestWebNotificationDestination(t *testing.T) {
	t.Setenv("WEB_NOTIFICATIONS_ENABLED", "true")
	t.Setenv("WEB_NOTIFICATIONS_URL", "https://notification.test/api/notifications")
	if _, err := LoadWebNotifications(false); err == nil {
		t.Fatal("sessions disabled")
	}
	if c, err := LoadWebNotifications(true); err != nil || !c.Enabled {
		t.Fatal("valid rejected")
	}
	for _, destination := range []string{
		"http://notification.test/api/notifications",
		"https://user:password@notification.test/api/notifications",
		"https://notification.test/api/notifications?owner=someone",
		"https://notification.test/api/notifications#fragment",
		"https://notification.test/api/notifications/../private",
		"https://notification.test/other",
	} {
		if ValidNotificationEndpoint(destination) {
			t.Fatal("unsafe destination accepted")
		}
	}
}
