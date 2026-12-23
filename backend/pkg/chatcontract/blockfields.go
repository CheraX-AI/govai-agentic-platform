package chatcontract

import (
	"net/url"
	"regexp"
	"strings"
	"unicode"
	"unicode/utf8"
)

// Field rules shared by every block type; agent-service applies the same rules.

const maxEmailLength = 254

// emailPattern is plain ASCII only, so a mailto link cannot carry ?, &, = or % parameters.
var emailPattern = regexp.MustCompile(`^[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$`)

// Draft cards use core-service's lowercase draft UUIDs and form field names.
var (
	draftIDPattern   = regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)
	fieldNamePattern = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)
)

func all(checks ...bool) error {
	for _, ok := range checks {
		if !ok {
			return ErrResponse
		}
	}

	return nil
}

func itemCount(n, min, max int) bool { return n >= min && n <= max }

// optional accepts a missing or null field; a present value must pass the rule.
func optional(value *string, rule func(string) bool) bool { return value == nil || rule(*value) }

// blockText is multi-line text: newlines and tabs are the only control characters allowed.
func blockText(value string) bool { return safeString(value, MaxBlockTextRunes, true) }

// blockLabel is a single line: no control characters at all.
func blockLabel(value string) bool { return safeString(value, MaxBlockLabelRunes, false) }

// blockEmail is a bare address whose domain labels are valid host labels.
func blockEmail(value string) bool {
	if len(value) > maxEmailLength || !emailPattern.MatchString(value) {
		return false
	}

	return validHostname(value[strings.LastIndexByte(value, '@')+1:])
}

func safeString(value string, maxRunes int, multiline bool) bool {
	if !utf8.ValidString(value) || blank(value) || utf8.RuneCountInString(value) > maxRunes {
		return false
	}

	for _, r := range value {
		if unicode.IsControl(r) && !(multiline && (r == '\n' || r == '\t')) {
			return false
		}
	}

	return !htmlTag(value)
}

// blank is true when only whitespace and zero-width characters remain; ZWJ inside real words is fine.
func blank(value string) bool {
	for _, r := range value {
		if !unicode.IsSpace(r) && !zeroWidth(r) {
			return false
		}
	}

	return true
}

func zeroWidth(r rune) bool {
	return r == 0x200b || r == 0x200c || r == 0x200d || r == 0x2060 || r == 0xfeff
}

// htmlTag finds "<" followed by a letter, "/", "!" or "?", the start of any HTML tag or comment.
func htmlTag(value string) bool {
	for i := 0; i+1 < len(value); i++ {
		if value[i] != '<' {
			continue
		}

		c := value[i+1]
		if (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '/' || c == '!' || c == '?' {
			return true
		}
	}

	return false
}

// govURL is an https link on gov.lk or a subdomain of it, without userinfo or port.
func govURL(value string) bool {
	host, _, ok := httpsHost(value)
	return ok && govHost(host)
}

// mapURL is a gov.lk link or a Google Maps link.
func mapURL(value string) bool {
	host, path, ok := httpsHost(value)
	if !ok {
		return false
	}

	if govHost(host) || host == "maps.google.com" {
		return true
	}

	return host == "www.google.com" && (path == "/maps" || strings.HasPrefix(path, "/maps/"))
}

// govHost matches the host exactly or by a ".gov.lk" suffix, never a substring.
func govHost(host string) bool { return host == "gov.lk" || strings.HasSuffix(host, ".gov.lk") }

// httpsHost reads the raw https URL text, returning its lowercase host and raw path.
func httpsHost(value string) (string, string, bool) {
	if len(value) <= len("https://") || len(value) > MaxBlockURLBytes || !strings.EqualFold(value[:8], "https://") {
		return "", "", false
	}

	for i := 0; i < len(value); i++ {
		c := value[i]
		if c <= ' ' || c >= 0x7f || c == '\\' {
			return "", "", false
		}

		// Every escape is complete, so no URL parser reads the text differently
		if c == '%' && (i+2 >= len(value) || !isHex(value[i+1]) || !isHex(value[i+2])) {
			return "", "", false
		}
	}

	// The authority is a bare host name: no userinfo, port, brackets or escapes
	rest := value[8:]
	end := strings.IndexAny(rest, "/?#")
	if end < 0 {
		end = len(rest)
	}

	host := strings.ToLower(rest[:end])
	if !validHostname(host) {
		return "", "", false
	}

	path := rest[end:]
	if cut := strings.IndexAny(path, "?#"); cut >= 0 {
		path = path[:cut]
	}

	if dotSegment(path) {
		return "", "", false
	}

	if _, err := url.Parse(value); err != nil {
		return "", "", false
	}

	return host, path, true
}

// validHostname has dot-separated labels of 1-63 letters, digits or hyphens, not starting or ending with a hyphen.
func validHostname(host string) bool {
	for _, label := range strings.Split(host, ".") {
		if len(label) == 0 || len(label) > 63 || label[0] == '-' || label[len(label)-1] == '-' {
			return false
		}

		for i := 0; i < len(label); i++ {
			c := label[i]
			if (c < 'a' || c > 'z') && (c < 'A' || c > 'Z') && (c < '0' || c > '9') && c != '-' {
				return false
			}
		}
	}

	return true
}

// dotSegment finds "." or ".." path segments, also written as %2e, which browsers resolve away.
func dotSegment(path string) bool {
	path = strings.ReplaceAll(strings.ToLower(path), "%2e", ".")
	return strings.Contains(path, "/./") || strings.Contains(path, "/../") ||
		strings.HasSuffix(path, "/.") || strings.HasSuffix(path, "/..")
}

func isHex(c byte) bool {
	return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')
}
