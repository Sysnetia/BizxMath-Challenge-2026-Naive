-- Internal QA counts. No financial values or third-party records belong in this schema.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'bizmath_team_metadata_reader') THEN
        CREATE ROLE bizmath_team_metadata_reader NOLOGIN;
    END IF;
END $$;

CREATE SCHEMA IF NOT EXISTS bizmath_team_finance;
REVOKE ALL ON SCHEMA bizmath_team_finance FROM PUBLIC;

CREATE TABLE IF NOT EXISTS bizmath_team_finance.slices (
    digest text PRIMARY KEY CHECK (digest ~ '^[0-9a-f]{64}$'),
    resource text NOT NULL,
    row_count integer NOT NULL CHECK (row_count > 0)
);
CREATE TABLE IF NOT EXISTS bizmath_team_finance.coverage (
    digest text NOT NULL REFERENCES bizmath_team_finance.slices,
    symbol text NOT NULL,
    period text NOT NULL,
    scope text NOT NULL,
    available bigint NOT NULL CHECK (available >= 0),
    missing bigint NOT NULL CHECK (missing >= 0),
    PRIMARY KEY (digest, symbol, period, scope)
);
CREATE TABLE IF NOT EXISTS bizmath_team_finance.editions (
    manifest_sha text PRIMARY KEY CHECK (manifest_sha ~ '^[0-9a-f]{64}$'),
    manifest jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);

REVOKE ALL ON ALL TABLES IN SCHEMA bizmath_team_finance FROM PUBLIC;
GRANT USAGE ON SCHEMA bizmath_team_finance TO bizmath_ingest, bizmath_team_metadata_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA bizmath_team_finance TO bizmath_team_metadata_reader;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA bizmath_team_finance TO bizmath_ingest;
