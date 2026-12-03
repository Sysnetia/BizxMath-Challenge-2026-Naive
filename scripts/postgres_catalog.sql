CREATE TABLE IF NOT EXISTS bizmath_metadata.catalog_blob (
    source_sha256 text PRIMARY KEY CHECK (source_sha256 ~ '^[a-f0-9]{64}$'),
    source_format text NOT NULL CHECK (source_format IN ('csv', 'json')),
    layout jsonb NOT NULL, row_count integer NOT NULL CHECK (row_count > 0)
);
CREATE TABLE IF NOT EXISTS bizmath_metadata.catalog_record (
    source_sha256 text NOT NULL REFERENCES bizmath_metadata.catalog_blob,
    ordinal integer NOT NULL CHECK (ordinal >= 0), section text NOT NULL,
    item_key text NOT NULL, payload jsonb NOT NULL,
    PRIMARY KEY (source_sha256, ordinal)
);
CREATE INDEX IF NOT EXISTS catalog_record_key ON bizmath_metadata.catalog_record (source_sha256, section, item_key);
CREATE TABLE IF NOT EXISTS bizmath_metadata.catalog_edition (
    edition_sha256 text PRIMARY KEY CHECK (edition_sha256 ~ '^[a-f0-9]{64}$'),
    manifest jsonb NOT NULL, imported_at timestamptz NOT NULL DEFAULT now()
);
REVOKE ALL ON bizmath_metadata.catalog_blob,bizmath_metadata.catalog_record,bizmath_metadata.catalog_edition
    FROM PUBLIC,bizmath_api,bizmath_web;
GRANT SELECT,INSERT ON bizmath_metadata.catalog_blob,bizmath_metadata.catalog_record,bizmath_metadata.catalog_edition
    TO bizmath_ingest;
GRANT USAGE ON SCHEMA bizmath_metadata TO bizmath_team_metadata_reader;
GRANT SELECT ON bizmath_metadata.catalog_blob,bizmath_metadata.catalog_record,bizmath_metadata.catalog_edition
    TO bizmath_team_metadata_reader;
