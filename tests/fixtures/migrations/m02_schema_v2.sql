PRAGMA user_version = 2;
CREATE TABLE m02_fixture_records (
    record_id TEXT PRIMARY KEY,
    lifecycle TEXT NOT NULL,
    source_id TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
