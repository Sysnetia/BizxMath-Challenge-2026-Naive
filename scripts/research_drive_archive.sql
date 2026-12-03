CREATE TABLE IF NOT EXISTS bizmath_team_drive.archive_catalog (
    sha256 text PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'), manifest bytea NOT NULL
);
CREATE TABLE IF NOT EXISTS bizmath_team_drive.archive_current (
    singleton boolean PRIMARY KEY CHECK(singleton), sha256 text NOT NULL REFERENCES bizmath_team_drive.archive_catalog
);
CREATE OR REPLACE VIEW bizmath_team_drive.published_archive AS
    SELECT c.sha256,e.manifest FROM bizmath_team_drive.archive_current c JOIN bizmath_team_drive.archive_catalog e USING(sha256);
REVOKE ALL ON bizmath_team_drive.archive_catalog,bizmath_team_drive.archive_current,
    bizmath_team_drive.published_archive FROM PUBLIC,bizmath_api,bizmath_web,bizmath_team_metadata_reader;
GRANT SELECT,INSERT ON bizmath_team_drive.archive_catalog,bizmath_team_drive.archive_current TO bizmath_ingest;
GRANT UPDATE (sha256) ON bizmath_team_drive.archive_current TO bizmath_ingest;
GRANT SELECT ON bizmath_team_drive.published_archive TO bizmath_team_metadata_reader;
