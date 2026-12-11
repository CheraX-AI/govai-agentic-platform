package config

import (
	"errors"
	"net/url"
	"os"
	"strings"
)

var ErrWebNotifications = errors.New("invalid browser notification configuration")

type WebNotifications struct {
	URL, CAFile string
}

// The upstream is fixed by the operator; a browser cannot choose a destination.

func LoadWebNotifications() (WebNotifications, error) {
	c := WebNotifications{
		URL:    os.Getenv("WEB_NOTIFICATIONS_URL"),
		CAFile: os.Getenv("WEB_NOTIFICATIONS_CA_FILE"),
	}
	if !ValidNotificationEndpoint(c.URL) {
		return WebNotifications{}, ErrWebNotifications
	}
	return c, nil
}

// ValidNotificationEndpoint excludes alternate paths, queries and embedded credentials.

func ValidNotificationEndpoint(endpoint string) bool {
	u, err := url.Parse(endpoint)
	if err != nil || u.Scheme != "https" || u.Hostname() == "" ||
		u.User != nil || u.Path != "/api/notifications" || u.RawPath != "" ||
		u.RawQuery != "" || u.ForceQuery || u.Fragment != "" ||
		strings.ContainsAny(endpoint, "\\ \t\r\n#") {
		return false
	}
	return true
}
