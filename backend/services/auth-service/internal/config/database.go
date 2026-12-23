package config

import (
	"encoding/base64"
	"errors"
	"os"
	"time"
)

// The allowed range of AUTH_DB_CHECK_TIMEOUT.
const (
	minCheckTimeout = time.Second
	maxCheckTimeout = 30 * time.Second
)

// Database configuration is kept separate so ordinary health-only development
// remains possible. DSNs and keys must never be formatted into logs.
type Database struct {
	URL             string
	DataKey, NICKey []byte
	// CheckTimeout raises the startup readiness checks' time limits for a remote development database; zero keeps them
	CheckTimeout time.Duration
}

// LoadDatabase validates the database address and encryption keys.
func LoadDatabase() (Database, error) {
	var c Database
	c.URL = os.Getenv("DATABASE_URL")
	if c.URL == "" {
		return c, nil
	}

	var err error
	c.DataKey, err = base64.StdEncoding.DecodeString(os.Getenv("PROFILE_DATA_KEY"))
	if err != nil || len(c.DataKey) != 32 {
		return Database{}, errors.New("PROFILE_DATA_KEY must be a base64-encoded 32-byte key")
	}

	c.NICKey, err = base64.StdEncoding.DecodeString(os.Getenv("NIC_INDEX_KEY"))
	if err != nil || len(c.NICKey) != 32 {
		return Database{}, errors.New("NIC_INDEX_KEY must be a base64-encoded 32-byte key")
	}

	// Optional, for a development machine far from its database; unset keeps the built-in limits
	if value := os.Getenv("AUTH_DB_CHECK_TIMEOUT"); value != "" {
		c.CheckTimeout, err = time.ParseDuration(value)
		if err != nil || c.CheckTimeout < minCheckTimeout || c.CheckTimeout > maxCheckTimeout {
			return Database{}, errors.New("AUTH_DB_CHECK_TIMEOUT must be a duration from 1s to 30s")
		}
	}

	return c, nil
}
