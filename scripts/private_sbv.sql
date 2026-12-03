CREATE SCHEMA IF NOT EXISTS bizmath_team_research;
REVOKE ALL ON SCHEMA bizmath_team_research FROM PUBLIC,bizmath_web,bizmath_api;
SET LOCAL search_path TO bizmath_team_research,pg_catalog;
CREATE TABLE IF NOT EXISTS sbv_slice (
 digest text PRIMARY KEY CHECK (digest ~ '^[0-9a-f]{64}$'), row_count integer NOT NULL CHECK (row_count>0)
);
CREATE TABLE IF NOT EXISTS sbv_fact (
 digest text NOT NULL REFERENCES sbv_slice, ordinal bigint NOT NULL, code text NOT NULL,
 period text NOT NULL, value numeric NOT NULL, payload jsonb NOT NULL,
 PRIMARY KEY (digest,ordinal)
);
CREATE INDEX IF NOT EXISTS sbv_fact_code_period ON sbv_fact(code,period);
CREATE TABLE IF NOT EXISTS sbv_edition (
 edition text PRIMARY KEY, policy_id text NOT NULL, source_sha256 text NOT NULL, slices text[] NOT NULL,
 rows integer NOT NULL, imported_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sbv_current (
 singleton boolean PRIMARY KEY CHECK (singleton), edition text NOT NULL REFERENCES sbv_edition
);
CREATE OR REPLACE VIEW sbv_observations AS
 SELECT f.ordinal,f.code,f.period,f.value,f.payload,e.edition,e.policy_id
 FROM sbv_current c JOIN sbv_edition e ON e.edition=c.edition
 CROSS JOIN LATERAL unnest(e.slices) AS s(digest) JOIN sbv_fact f ON f.digest=s.digest;
REVOKE ALL ON ALL TABLES IN SCHEMA bizmath_team_research FROM PUBLIC,bizmath_web,bizmath_api;
GRANT USAGE ON SCHEMA bizmath_team_research TO bizmath_ingest,bizmath_team_metadata_reader;
GRANT SELECT,INSERT ON sbv_slice,sbv_fact,sbv_edition,sbv_current TO bizmath_ingest;
GRANT UPDATE (edition) ON sbv_current TO bizmath_ingest;
GRANT SELECT ON sbv_observations TO bizmath_ingest,bizmath_team_metadata_reader;
