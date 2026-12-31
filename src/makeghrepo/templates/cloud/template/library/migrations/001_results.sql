CREATE TABLE IF NOT EXISTS results (
  id INTEGER PRIMARY KEY,
  recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  characters INTEGER NOT NULL CHECK (characters >= 0),
  words INTEGER NOT NULL CHECK (words BETWEEN 0 AND characters)
) STRICT;
PRAGMA user_version = 1;
