package profile

import (
	"errors"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/CheraX-AI/govai-agentic-platform/backend/pkg/fieldcrypt"
)

// ErrConfig is returned for any invalid document extraction setting; it never holds a value.
var ErrConfig = errors.New("invalid document extraction configuration")

var consentVersionPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]{0,39}$`)

// Config holds the document extraction settings; with Enabled false nothing else is set.
type Config struct {
	Enabled        bool
	DocumentTypes  []string
	ConsentVersion string
	MaxImageBytes  int64
	Workers        int
	PollInterval   time.Duration
	MaxAttempts    int
	Retention      time.Duration
	AgentTimeout   time.Duration
	Ring           *fieldcrypt.Ring
}

// LoadConfig reads the CORE_EXTRACTION_* and CORE_FIELD_* settings; extraction is off unless exactly "true".
func LoadConfig() (Config, error) {
	if os.Getenv("CORE_EXTRACTION_ENABLED") != "true" {
		return Config{}, nil
	}

	config := Config{Enabled: true}

	types, err := documentTypes(os.Getenv("CORE_EXTRACTION_DOCUMENT_TYPES"))
	if err != nil {
		return Config{}, err
	}
	config.DocumentTypes = types

	config.ConsentVersion = os.Getenv("CORE_EXTRACTION_CONSENT_VERSION")
	if !consentVersionPattern.MatchString(config.ConsentVersion) {
		return Config{}, ErrConfig
	}

	if config.MaxImageBytes, err = intSetting("CORE_EXTRACTION_MAX_IMAGE_BYTES", 5<<20, 1<<20, 6<<20); err != nil {
		return Config{}, err
	}

	workers, err := intSetting("CORE_EXTRACTION_WORKERS", 1, 1, 4)
	if err != nil {
		return Config{}, err
	}
	config.Workers = int(workers)

	attempts, err := intSetting("CORE_EXTRACTION_MAX_ATTEMPTS", 3, 1, 5)
	if err != nil {
		return Config{}, err
	}
	config.MaxAttempts = int(attempts)

	if config.PollInterval, err = durationSetting("CORE_EXTRACTION_POLL_INTERVAL", 2*time.Second, 500*time.Millisecond, 30*time.Second); err != nil {
		return Config{}, err
	}

	if config.Retention, err = durationSetting("CORE_EXTRACTION_RETENTION", 24*time.Hour, time.Hour, 168*time.Hour); err != nil {
		return Config{}, err
	}

	if config.AgentTimeout, err = durationSetting("CORE_EXTRACTION_AGENT_TIMEOUT", 60*time.Second, 10*time.Second, 60*time.Second); err != nil {
		return Config{}, err
	}

	config.Ring, err = fieldcrypt.ParseRing(
		os.Getenv("CORE_FIELD_DATA_KEY"), os.Getenv("CORE_FIELD_DATA_KEY_ID"), os.Getenv("CORE_FIELD_OLD_DATA_KEYS"))
	if err != nil {
		return Config{}, ErrConfig
	}

	return config, nil
}

func documentTypes(value string) ([]string, error) {
	if value == "" {
		return nil, ErrConfig
	}

	var types []string
	for _, item := range strings.Split(value, ",") {
		item = strings.TrimSpace(item)
		if item != DocumentNIC && item != DocumentBirthCertificate {
			return nil, ErrConfig
		}
		for _, seen := range types {
			if seen == item {
				return nil, ErrConfig
			}
		}

		types = append(types, item)
	}

	return types, nil
}

func intSetting(key string, fallback, minimum, maximum int64) (int64, error) {
	value := os.Getenv(key)
	if value == "" {
		return fallback, nil
	}

	number, err := strconv.ParseInt(value, 10, 64)
	if err != nil || strconv.FormatInt(number, 10) != value || number < minimum || number > maximum {
		return 0, ErrConfig
	}

	return number, nil
}

func durationSetting(key string, fallback, minimum, maximum time.Duration) (time.Duration, error) {
	value := os.Getenv(key)
	if value == "" {
		return fallback, nil
	}

	duration, err := time.ParseDuration(value)
	if err != nil || duration < minimum || duration > maximum {
		return 0, ErrConfig
	}

	return duration, nil
}
