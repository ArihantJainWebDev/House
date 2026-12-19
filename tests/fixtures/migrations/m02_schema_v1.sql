PRAGMA user_version = 1;
CREATE TABLE m02_fixture_records (
    record_id TEXT PRIMARY KEY,
    lifecycle TEXT NOT NULL,
    source_id TEXT NOT NULL
);
