package postgres

import (
	"sync/atomic"
	"time"
)

// checkFloor is the configured lowest time limit for startup readiness checks; zero keeps the built-in limits.
var checkFloor atomic.Int64

// SetCheckTimeout lets readiness checks wait at least d, for a database far from a development machine; it never shortens a limit.
func SetCheckTimeout(d time.Duration) { checkFloor.Store(int64(d)) }

// checkTimeout is a readiness check's built-in limit, or the configured one when that is longer.
func checkTimeout(base time.Duration) time.Duration {
	if floor := time.Duration(checkFloor.Load()); floor > base {
		return floor
	}

	return base
}
