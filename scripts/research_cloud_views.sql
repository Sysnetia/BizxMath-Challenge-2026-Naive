-- Edition-scoped companion tables for the authenticated research UI.
CREATE TABLE IF NOT EXISTS bizmath_team_finance.ui_slice (
    name text NOT NULL, sha256 text NOT NULL, rows bigint NOT NULL,
    PRIMARY KEY (name,sha256), CHECK(sha256 ~ '^[a-f0-9]{64}$' AND rows >= 0)
);
CREATE TABLE IF NOT EXISTS bizmath_team_finance.ui_binding (
    edition text NOT NULL, name text NOT NULL, sha256 text NOT NULL,
    PRIMARY KEY (edition,name), FOREIGN KEY(name,sha256) REFERENCES bizmath_team_finance.ui_slice
);
CREATE TABLE IF NOT EXISTS bizmath_team_finance.ui_sources (
    digest text NOT NULL,id bigint NOT NULL,source_sha256 text NOT NULL,source_url text,sources_json text NOT NULL,
    PRIMARY KEY(digest,id)
);
CREATE TABLE IF NOT EXISTS bizmath_team_finance.ui_reports (
    digest text NOT NULL,document_id text NOT NULL, version text NOT NULL,title text NOT NULL,publisher text NOT NULL,
    report_type text NOT NULL,reference_period text,publication_date text,source_url text NOT NULL,
    rights_status text NOT NULL,symbol text NOT NULL, PRIMARY KEY(digest,document_id,version)
);
CREATE TABLE IF NOT EXISTS bizmath_team_finance.ui_periods (
    digest text NOT NULL,symbol text NOT NULL,fiscal_period text,price_date text,PRIMARY KEY(digest,symbol)
);
CREATE TABLE IF NOT EXISTS bizmath_team_finance.ui_run (
    digest text NOT NULL, seq bigint NOT NULL,release_id text NOT NULL,created_at text NOT NULL,
    changed_resources text NOT NULL,changed_rows bigint NOT NULL,"authorization" text NOT NULL,PRIMARY KEY(digest,seq)
);
GRANT SELECT, INSERT ON bizmath_team_finance.ui_slice,bizmath_team_finance.ui_binding,
    bizmath_team_finance.ui_sources,bizmath_team_finance.ui_reports,bizmath_team_finance.ui_periods,
    bizmath_team_finance.ui_run TO bizmath_ingest;
