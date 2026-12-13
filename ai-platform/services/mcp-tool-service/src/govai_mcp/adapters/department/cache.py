"""A small in-process time-limited cache for public, versioned department data."""

import time


class TtlCache:
    """Keep values for a fixed number of seconds; zero seconds turns it off."""

    def __init__(self, seconds, max_entries=256, clock=time.monotonic):

        # Store the settings and an empty entry table
        self.seconds = seconds
        self.max_entries = max_entries
        self.clock = clock
        self.entries = {}

    def get(self, key):
        """Return the stored value, or None when missing, expired or disabled."""

        # A disabled cache never hits
        if self.seconds == 0:
            return None

        # Look the key up
        entry = self.entries.get(key)
        if entry is None:
            return None

        # Drop the entry once it has expired
        expires_at, value = entry
        if self.clock() >= expires_at:
            del self.entries[key]
            return None

        return value

    def put(self, key, value):
        """Store a value; a full cache is cleared first to stay bounded."""

        # A disabled cache stores nothing
        if self.seconds == 0:
            return

        # Clear everything when a new key would exceed the size limit
        if key not in self.entries and len(self.entries) >= self.max_entries:
            self.entries.clear()

        # Save the value with its expiry time
        self.entries[key] = (self.clock() + self.seconds, value)
