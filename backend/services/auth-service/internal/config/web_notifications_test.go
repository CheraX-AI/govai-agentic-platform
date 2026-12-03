package config

import "testing"

func TestWebNotificationDestination(t *testing.T) {
	if _, err := LoadWebNotifications(); err == nil {
		t.Fatal("missing destination accepted")
	}
	t.Setenv("WEB_NOTIFICATIONS_URL", "https://notification.test/api/notifications")
	if _, err := LoadWebNotifications(); err != nil {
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
