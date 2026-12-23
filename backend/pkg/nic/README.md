# nic

Shared Go package that parses Sri Lankan NIC numbers and reads the birth date and gender they encode.

- `Parse` accepts 12 digits, or 9 digits and a V/X suffix. It never trims or repairs; callers clean OCR text first.
- `BirthParts`, `MatchesBirthDate` and `MatchesGender` read the encoded year digits, day and gender. Old numbers never get a century.
- `Number` redacts itself in `fmt`, `slog` and JSON. Syntax is not authenticity or ownership.

Test data in `testdata/nic_cases.json` is synthetic and shared in spirit with the Python extraction agent tests.
