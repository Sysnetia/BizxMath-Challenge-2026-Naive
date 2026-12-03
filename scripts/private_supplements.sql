SET LOCAL search_path = bizmath_team_research, pg_catalog;
CREATE TABLE IF NOT EXISTS supplement_source (
    digest text PRIMARY KEY CHECK (digest ~ '^[a-f0-9]{64}$'),
    source_format text NOT NULL, layout jsonb NOT NULL, records integer NOT NULL CHECK (records>=0)
);
CREATE TABLE IF NOT EXISTS supplement_record (
    digest text REFERENCES supplement_source, ordinal integer NOT NULL, body jsonb NOT NULL,
    PRIMARY KEY (digest,ordinal)
);
CREATE TABLE IF NOT EXISTS supplement_file (
    edition text NOT NULL, path text NOT NULL, digest text NOT NULL REFERENCES supplement_source,
    PRIMARY KEY (edition,path)
);
CREATE TABLE IF NOT EXISTS supplement_current (
    singleton boolean PRIMARY KEY CHECK (singleton), edition text NOT NULL
);
CREATE OR REPLACE VIEW supplemental_archive AS
    SELECT f.edition,f.path,f.digest,s.source_format,s.layout,r.ordinal,r.body
    FROM supplement_current c JOIN supplement_file f USING (edition)
    JOIN supplement_source s USING (digest) JOIN supplement_record r USING (digest);
GRANT SELECT,INSERT ON supplement_source,supplement_record,supplement_file,supplement_current TO bizmath_ingest;
GRANT UPDATE (edition) ON supplement_current TO bizmath_ingest;
GRANT SELECT ON supplemental_archive TO bizmath_team_metadata_reader,bizmath_ingest;
